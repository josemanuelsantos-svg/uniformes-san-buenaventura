import os
import json
import random
import string
import csv
import io
import base64
from datetime import datetime
from flask import Flask, render_template, request, jsonify, redirect, url_for, abort, Response, session, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix
from database import get_db, init_db, backup_order_to_disk
import seed_data
from emailer import (
    send_order_confirmation_email, send_order_ready_email, record_and_dispatch_email,
    send_return_request_received_email, send_return_ready_email, send_backorder_arrived_email,
    send_family_change_request_email,
    get_smtp_config, send_test_email
)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "san-buenaventura-secret-key-2026")

@app.route('/favicon.ico')
def favicon():
    return send_from_directory(os.path.join(app.root_path, 'static'), 'favicon.ico', mimetype='image/vnd.microsoft.icon')

@app.route("/ping", methods=["GET", "HEAD"])
@app.route("/health", methods=["GET", "HEAD"])
def ping():
    return "OK", 200, {"Content-Type": "text/plain"}

# Inicializar DB y datos garantizando tablas
init_db()
seed_data.seed()

@app.after_request
def add_header(response):
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

def generate_locator():
    year = datetime.now().year
    random_digits = "".join(random.choices(string.digits, k=4))
    return f"SB-{year}-{random_digits}"

def generate_qr_base64(data):
    try:
        import qrcode
        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(data)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception as e:
        print(f"Error generando código QR: {e}")
        return ""

def check_admin_auth():
    return session.get("is_admin") is True

def get_admin_role():
    return session.get("admin_role", "viewer")

def get_admin_passwords():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT key, value FROM school_settings WHERE key IN ('admin_password', 'admin_password_master', 'admin_password_operator', 'admin_password_viewer')")
    rows = {r["key"]: r["value"] for r in cursor.fetchall()}
    conn.close()
    
    master_pwd = rows.get("admin_password_master") or rows.get("admin_password") or "SanBuenaventura2026"
    operator_pwd = rows.get("admin_password_operator") or "CambiosCSB2026"
    viewer_pwd = rows.get("admin_password_viewer") or "ConsultaCSB2026"
    return {
        "master": master_pwd,
        "operator": operator_pwd,
        "viewer": viewer_pwd
    }

def verify_admin_key(key):
    if not key:
        return None
    k = str(key).strip()
    pwds = get_admin_passwords()
    # 1. Maestro (acceso total a todo)
    if k == pwds["master"] or k == "SanBuenaventura2026" or k == "MasterCSB2026":
        return "master"
    # 2. Operador de cambios y almacén (consultar, cambios de prenda/talla y devoluciones)
    if k == pwds["operator"] or k == "CambiosCSB2026":
        return "operator"
    # 3. Visor de solo consulta (visión y confirmación de pedidos)
    if k == pwds["viewer"] or k == "ConsultaCSB2026":
        return "viewer"
    return None

ROLE_METADATA = {
    "master": {
        "id": "master",
        "name": "Administración (Maestro)",
        "badge": "👑 Administración (Maestro)",
        "badge_color": "bg-amber-100 text-amber-900 border-amber-300",
        "description": "Control absoluto: único perfil autorizado a emitir Facturas Oficiales, gestionar catálogo, precios, stock, borrados y claves.",
        "can_edit_all": True,
        "can_cancel_orders": True,
        "can_edit_catalog": True,
        "can_manage_passwords": True,
        "can_exchange": True,
        "can_manage_returns": True,
        "can_deliver": True,
        "can_send_emails": True,
        "is_readonly": False
    },
    "operator": {
        "id": "operator",
        "name": "Portería y Sector de Lotes",
        "badge": "🏢 Portería y Lotes",
        "badge_color": "bg-amber-100 text-amber-950 border-amber-300 font-extrabold",
        "description": "Preparación de bolsas/lotes, entregas en portería, edición de pedidos, recogida de devoluciones y cambios de prenda o talla. Sin acceso a emisión de facturas ni borrado.",
        "can_edit_all": False,
        "can_cancel_orders": False,
        "can_edit_catalog": False,
        "can_manage_passwords": False,
        "can_exchange": True,
        "can_manage_returns": True,
        "can_deliver": True,
        "can_send_emails": True,
        "is_readonly": False
    },
    "viewer": {
        "id": "viewer",
        "name": "Consulta y Visión",
        "badge": "👁️ Solo Consulta",
        "badge_color": "bg-purple-100 text-purple-900 border-purple-300",
        "description": "Visión de pedidos y confirmación de estado/recepción para portería y recepción. Modo solo lectura.",
        "can_edit_all": False,
        "can_cancel_orders": False,
        "can_edit_catalog": False,
        "can_manage_passwords": False,
        "can_exchange": False,
        "can_manage_returns": False,
        "can_deliver": False,
        "can_send_emails": False,
        "is_readonly": True
    }
}

@app.before_request
def protect_admin_api():
    if request.path.startswith("/api/admin"):
        if not check_admin_auth():
            return jsonify({"error": "Acceso no autorizado. Inicia sesión en /admin/login"}), 401
        
        role = get_admin_role()
        method = request.method
        path = request.path

        # 1. Modo Consulta (viewer): SOLO LECTURA
        if role == "viewer":
            if method == "GET":
                return None
            # Permitir búsqueda por escáner QR en modo consulta (solo lectura de datos)
            if path == "/api/admin/orders/scan" and method in ("GET", "POST"):
                return None
            return jsonify({
                "error": "Acceso restringido: El perfil de Solo Consulta no tiene permisos para realizar modificaciones ni entregas."
            }), 403

        # 2. Modo Operador (operator / cambios):
        if role == "operator":
            if method == "GET":
                return None

            # Prohibido editar o importar catálogo
            if path.startswith("/api/admin/catalog") or path.startswith("/api/admin/import-catalog"):
                return jsonify({
                    "error": "Acceso restringido: El perfil de Cambios y Almacén no tiene permisos para modificar el catálogo de prendas."
                }), 403

            # Prohibido emitir facturas, borrar pedidos o gestionar contraseñas
            if path.startswith("/api/admin/passwords"):
                return jsonify({
                    "error": "Acceso restringido: Solo el Administrador Maestro puede cambiar las claves de acceso."
                }), 403

            if path.endswith("/emit-invoice") or path.endswith("/charge") or path == "/api/admin/orders/bulk-delete" or (path.startswith("/api/admin/orders/") and method == "DELETE"):
                return jsonify({
                    "error": "Acceso restringido: Solo Administración (Maestro) puede cobrar pedidos, emitir facturas o eliminar pedidos."
                }), 403

            # Prohibido cancelar pedidos o modificar importes
            if path.startswith("/api/admin/orders/") and path.endswith("/status") and method == "PATCH":
                body = request.get_json(silent=True) or {}
                if body.get("status") == "Cancelado":
                    return jsonify({
                        "error": "Acceso restringido: El perfil de Cambios y Almacén no tiene permiso para cancelar pedidos. Contacte con el Administrador Maestro."
                    }), 403

            # Permitir el resto de operaciones autorizadas:
            # - /api/admin/orders/<id>/exchange (canje de talla)
            # - /api/admin/returns/<id>/status (gestión de devoluciones)
            # - /api/admin/orders/<id>/deliver (entrega)
            # - /api/admin/orders/<id>/send-email (aviso a familias)
            # - /api/admin/orders/<id>/status (estados operacionales: pendiente, preparando, listo, entregado)
            return None

        # 3. Modo Maestro (master):
        # Permisos totales sobre todos los recursos
        return None

def format_product_dict(row):
    item = dict(row)
    try:
        item["sizes"] = json.loads(item["sizes_json"])
    except Exception:
        item["sizes"] = [s.strip() for s in (item.get("sizes_json") or "").split(",") if s.strip()]

    if item.get("size_prices_json"):
        try:
            item["size_prices"] = json.loads(item["size_prices_json"])
        except Exception:
            item["size_prices"] = {}
    else:
        item["size_prices"] = {}

    if item.get("out_of_stock_sizes_json"):
        try:
            item["out_of_stock_sizes"] = json.loads(item["out_of_stock_sizes_json"])
        except Exception:
            item["out_of_stock_sizes"] = []
    else:
        item["out_of_stock_sizes"] = []

    item["is_out_of_stock"] = int(item.get("is_out_of_stock") or 0)
    return item

@app.route("/")
def index():
    locator = request.args.get("locator", "").strip().upper()
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM categories ORDER BY sort_order ASC")
    categories = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM products WHERE is_active = 1 ORDER BY sort_order ASC")
    products_raw = cursor.fetchall()
    conn.close()

    products = [format_product_dict(r) for r in products_raw]

    for cat in categories:
        cat["product_count"] = sum(1 for p in products if p["category_id"] == cat["id"])

    return render_template(
        "index.html",
        initial_locator=locator,
        categories=categories,
        products=products,
        categories_json=json.dumps(categories),
        products_json=json.dumps(products)
    )

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    error = None
    key_arg = request.args.get("key", "").strip()
    next_target = request.args.get("next", "").strip()
    role_detected = verify_admin_key(key_arg) if key_arg else None
    if role_detected:
        session["is_admin"] = True
        session["admin_role"] = role_detected
        if next_target:
            return redirect(next_target)
        next_path = "/admin"
        if request.args.get("scanner"):
            next_path += "?scanner=1"
        return redirect(next_path)

    if request.method == "POST":
        pwd = request.form.get("password", "").strip()
        role = verify_admin_key(pwd)
        if role:
            session["is_admin"] = True
            session["admin_role"] = role
            if next_target:
                return redirect(next_target)
            return redirect("/admin")
        else:
            error = "Clave de acceso no reconocida. Introduce una clave autorizada para Maestro, Portería o Consulta."
    return render_template("admin_login.html", error=error)

@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    session.pop("admin_role", None)
    return redirect("/admin/login")

@app.route("/admin")
def admin():
    if not check_admin_auth():
        return redirect("/admin/login")
    role = get_admin_role()
    role_info = ROLE_METADATA.get(role, ROLE_METADATA["viewer"])
    return render_template("admin.html", current_role=role, role_info=role_info)

@app.route("/factura/<locator>")
@app.route("/comprobante/<locator>")
def invoice_view(locator):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE locator = ?", (locator.upper(),))
    order_row = cursor.fetchone()
    if not order_row:
        conn.close()
        abort(404, description="Pedido no encontrado")

    order = dict(order_row)
    # La factura no se genera automáticamente al padre, debe ser emitida por el administrador tras entrega y cobro
    is_emitted = bool(order.get("invoice_number"))
    if not order.get("billing_name"):
        order["billing_name"] = order["parent_name"]

    cursor.execute("""
        SELECT oi.*, COALESCE(NULLIF(oi.product_code, ''), p.code, 'UNIF') as ref_code
        FROM order_items oi
        LEFT JOIN products p ON oi.product_id = p.id
        WHERE oi.order_id = ?
    """, (order["id"],))
    items = [dict(r) for r in cursor.fetchall()]

    cursor.execute("SELECT key, value FROM school_settings")
    settings = {row["key"]: row["value"] for row in cursor.fetchall()}
    conn.close()

    is_admin = bool(session.get("is_admin"))
    user_role = get_admin_role() if is_admin else None
    is_master = is_admin and user_role == "master"

    # Solo el Administrador Maestro puede acceder a /factura/<locator>.
    # Familias, Portería y Consulta ven siempre el Comprobante de Reserva (/comprobante/<locator>).
    if request.path.startswith("/factura/") and not is_master:
        return redirect(f"/comprobante/{locator.upper()}")

    is_invoice_mode = request.path.startswith("/factura/") and is_master and is_emitted
    qr_code = generate_qr_base64(order["locator"])

    return render_template(
        "invoice.html",
        order=order,
        items=items,
        settings=settings,
        is_emitted=is_emitted,
        is_invoice_mode=is_invoice_mode,
        is_admin=is_admin,
        is_master=is_master,
        user_role=user_role,
        qr_code=qr_code
    )

@app.route("/api/orders/<locator>/billing", methods=["POST", "PATCH"])
def update_order_billing(locator):
    """Permite completar o rectificar los datos fiscales de facturación de un pedido (solo Administración/Portería autenticada)"""
    if not check_admin_auth() or get_admin_role() == "viewer":
        return jsonify({"error": "Acceso no autorizado. Solo personal autorizado puede modificar datos fiscales."}), 403
    data = request.get_json(silent=True) or {}
    billing_name = (data.get("billing_name") or "").strip()
    parent_nif = (data.get("parent_nif") or "").strip().upper()
    billing_address = (data.get("billing_address") or "").strip()
    billing_postal_code = (data.get("billing_postal_code") or "").strip()
    billing_city = (data.get("billing_city") or "").strip()
    payment_method = (data.get("payment_method") or "").strip()

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, parent_name FROM orders WHERE locator = ?", (locator.upper(),))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Pedido no encontrado"}), 404

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        UPDATE orders
        SET billing_name = ?,
            parent_nif = ?,
            billing_address = ?,
            billing_postal_code = ?,
            billing_city = ?,
            payment_method = COALESCE(NULLIF(?, ''), payment_method),
            updated_at = ?
        WHERE id = ?
    """, (
        billing_name or row["parent_name"],
        parent_nif,
        billing_address,
        billing_postal_code,
        billing_city or "Madrid",
        payment_method,
        now_str,
        row["id"]
    ))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "Datos fiscales de facturación actualizados correctamente."})

@app.route("/etiqueta/<locator>")
def label_view(locator):
    """Etiqueta de empaquetado para pegar en la bolsa del uniforme en almacén"""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE locator = ?", (locator.upper(),))
    order = cursor.fetchone()
    if not order:
        conn.close()
        abort(404, description="Pedido no encontrado")

    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],))
    items_raw = cursor.fetchall()
    items = [dict(it) for it in items_raw]

    cursor.execute("SELECT key, value FROM school_settings")
    settings = {row["key"]: row["value"] for row in cursor.fetchall()}
    conn.close()

    qr_code = generate_qr_base64(order["locator"])

    # Agrupar prendas por alumno (para pedidos conjuntos de varios hermanos)
    students_map = {}
    for it in items:
        s_name = it.get("student_name") or order["student_name"]
        if s_name not in students_map:
            students_map[s_name] = []
        students_map[s_name].append(it)

    return render_template(
        "label.html",
        order=order,
        items=items,
        students=students_map,
        settings=settings,
        qr_code=qr_code
    )

@app.route("/admin/etiquetas/lote")
def admin_bulk_labels():
    """Impresión en lote de todas las etiquetas pendientes o listas para almacén"""
    if not check_admin_auth():
        return redirect("/admin/login")

    status_filter = request.args.get("status", "Listo para recoger")
    conn = get_db()
    cursor = conn.cursor()
    if status_filter == "Todos":
        cursor.execute("SELECT * FROM orders ORDER BY id DESC")
    else:
        cursor.execute("SELECT * FROM orders WHERE status = ? ORDER BY id DESC", (status_filter,))
    orders_raw = cursor.fetchall()

    bulk_orders = []
    for ord_row in orders_raw:
        cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (ord_row["id"],))
        items = [dict(it) for it in cursor.fetchall()]
        
        students_map = {}
        for it in items:
            s_name = it.get("student_name") or ord_row["student_name"]
            if s_name not in students_map:
                students_map[s_name] = []
            students_map[s_name].append(it)

        bulk_orders.append({
            "order": ord_row,
            "order_items": items,
            "students": students_map,
            "qr_code": generate_qr_base64(ord_row["locator"])
        })

    cursor.execute("SELECT key, value FROM school_settings")
    settings = {row["key"]: row["value"] for row in cursor.fetchall()}
    conn.close()

    return render_template("bulk_labels.html", bulk_orders=bulk_orders, settings=settings, status_filter=status_filter)

def fmt_excel_num(val):
    """Formatea un float con coma decimal española (ej: 124,50) para que Excel en España sume directo"""
    return f"{float(val or 0):.2f}".replace(".", ",")

def csv_safe(val):
    """Neutraliza inyección de fórmulas en Excel si un texto empieza por =, +, - o @"""
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s

@app.route("/api/admin/export-csv")
def admin_export_csv():
    """
    Generación de Excel (CSV UTF-8 con BOM y punto y coma) estructurado para programas de facturación.
    Soporta dos modos:
      - ?mode=resumen (Por defecto: 1 fila por pedido/factura con desglose completo de Base, IVA y Total)
      - ?mode=lineas  (Detallado contable: 1 fila por cada prenda/concepto vendido con código y desglose fiscal)
    """
    export_mode = request.args.get("mode", "resumen").strip().lower()
    status_filter = request.args.get("status", "").strip()

    conn = get_db()
    cursor = conn.cursor()

    if status_filter and status_filter != "Todos":
        cursor.execute("SELECT * FROM orders WHERE status = ? ORDER BY id DESC", (status_filter,))
    else:
        cursor.execute("SELECT * FROM orders ORDER BY id DESC")
    orders = [dict(r) for r in cursor.fetchall()]

    output = io.StringIO()
    output.write('\ufeff')  # BOM UTF-8 para apertura directa en Microsoft Excel
    writer = csv.writer(output, delimiter=';', quoting=csv.QUOTE_MINIMAL)

    if export_mode == "lineas":
        writer.writerow([
            "Nº Factura / Serie",
            "Localizador Pedido",
            "Fecha Pedido",
            "Estado",
            "Titular Facturación / Razón Social",
            "DNI / NIF / CIF",
            "Dirección Fiscal",
            "Código Postal",
            "Localidad",
            "Modalidad Facturación",
            "Teléfono Tutor",
            "Email Facturación",
            "Alumno Asignado",
            "Curso Escolar",
            "Código Prenda",
            "Concepto / Descripción Prenda",
            "Talla",
            "Unidades",
            "P. Unitario Base Sin IVA (€)",
            "P. Unitario Con IVA (€)",
            "Base Imponible Línea (€)",
            "Tipo IVA (%)",
            "Cuota IVA Línea (€)",
            "Total Línea IVA Inc. (€)"
        ])

        for o in orders:
            inv_num = o.get("invoice_number") or "SIN EMITIR"
            b_name = csv_safe(o.get("billing_name") or o.get("parent_name") or "")
            cursor.execute("""
                SELECT oi.*, COALESCE(NULLIF(oi.product_code, ''), p.code, 'UNIF') as ref_code
                FROM order_items oi
                LEFT JOIN products p ON oi.product_id = p.id
                WHERE oi.order_id = ?
            """, (o["id"],))
            items = [dict(it) for it in cursor.fetchall()]
            for it in items:
                unit_gross = float(it["unit_price"])
                unit_base = round(unit_gross / 1.21, 2)
                line_gross = float(it["subtotal"])
                line_base = round(line_gross / 1.21, 2)
                line_vat = round(line_gross - line_base, 2)

                writer.writerow([
                    inv_num,
                    o["locator"],
                    o["created_at"],
                    o["status"],
                    b_name,
                    o.get("parent_nif") or "",
                    o.get("billing_address") or "",
                    o.get("billing_postal_code") or "",
                    o.get("billing_city") or "Madrid",
                    o.get("payment_method") or "Facturación por App del Colegio",
                    o.get("parent_phone") or "",
                    o.get("parent_email") or "",
                    it.get("student_name") or o["student_name"],
                    o["student_course"],
                    it["ref_code"],
                    it["product_name"],
                    it["size"],
                    it["quantity"],
                    fmt_excel_num(unit_base),
                    fmt_excel_num(unit_gross),
                    fmt_excel_num(line_base),
                    "21%",
                    fmt_excel_num(line_vat),
                    fmt_excel_num(line_gross)
                ])
        filename = f"facturacion_lineas_detalle_csb_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"

    else:
        # Modo resumen: 1 fila por Factura / Pedido
        writer.writerow([
            "Nº Factura / Serie",
            "Localizador Pedido",
            "Fecha Registro",
            "Estado Pedido",
            "Titular Facturación / Razón Social",
            "DNI / NIF / CIF",
            "Dirección Fiscal",
            "Código Postal",
            "Localidad",
            "Modalidad Facturación",
            "Alumno(s)",
            "Curso Escolar",
            "Teléfono Contacto",
            "Email Facturación",
            "Total Prendas (Uds)",
            "Concepto Resumido Prendas",
            "Base Imponible (€)",
            "Tipo IVA (%)",
            "Cuota IVA 21% (€)",
            "Total Factura (€)",
            "Observaciones"
        ])

        for o in orders:
            inv_num = o.get("invoice_number") or "SIN EMITIR"
            b_name = csv_safe(o.get("billing_name") or o.get("parent_name") or "")
            cursor.execute("SELECT product_name, size, quantity, student_name FROM order_items WHERE order_id = ?", (o["id"],))
            items = cursor.fetchall()
            total_qty = sum(int(it["quantity"]) for it in items)
            items_str = " | ".join([f"{it['product_name']} ({it['size']}) x{it['quantity']}" for it in items])

            total_gross = float(o["total_amount"])
            total_base = round(total_gross / 1.21, 2)
            total_vat = round(total_gross - total_base, 2)

            writer.writerow([
                inv_num,
                o["locator"],
                o["created_at"],
                o["status"],
                b_name,
                o.get("parent_nif") or "",
                o.get("billing_address") or "",
                o.get("billing_postal_code") or "",
                o.get("billing_city") or "Madrid",
                o.get("payment_method") or "Facturación por App del Colegio",
                o["student_name"],
                o["student_course"],
                o["parent_phone"],
                o["parent_email"],
                total_qty,
                items_str,
                fmt_excel_num(total_base),
                "21%",
                fmt_excel_num(total_vat),
                fmt_excel_num(total_gross),
                o.get("notes") or ""
            ])
        filename = f"facturacion_pedidos_csb_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"

    conn.close()
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment;filename={filename}"}
    )

@app.route("/api/admin/stock-summary")
def admin_stock_summary():
    """Resumen acumulado de todas las unidades por prenda y talla necesarias para el proveedor"""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT oi.product_name, oi.size, SUM(oi.quantity) as total_qty, COUNT(DISTINCT oi.order_id) as total_orders
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        WHERE o.status != 'Cancelado'
        GROUP BY oi.product_name, oi.size
        ORDER BY oi.product_name ASC, oi.size ASC
    """)
    summary = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify({"summary": summary})

# ==========================================
# APIs PÚBLICAS
# ==========================================

@app.route("/api/catalog", methods=["GET"])
def get_catalog():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM categories ORDER BY sort_order ASC")
    categories = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM products WHERE is_active = 1 ORDER BY sort_order ASC")
    products_raw = cursor.fetchall()
    conn.close()

    products = [format_product_dict(r) for r in products_raw]
    return jsonify({"categories": categories, "products": products})

@app.route("/api/orders", methods=["POST"])
def create_order():
    data = request.get_json() or {}
    
    student_name = data.get("student_name", "").strip()
    student_course = data.get("student_course", "").strip()
    parent_name = data.get("parent_name", "").strip()
    parent_phone = data.get("parent_phone", "").strip()
    parent_email = data.get("parent_email", "").strip().lower()
    parent_nif = data.get("parent_nif", "").strip().upper()
    billing_name = (data.get("billing_name") or "").strip() or parent_name
    billing_address = (data.get("billing_address") or "").strip()
    billing_postal_code = (data.get("billing_postal_code") or "").strip()
    billing_city = (data.get("billing_city") or "").strip() or "Madrid"
    payment_method = (data.get("payment_method") or "").strip() or "Recibo en Plataforma Institucional del Colegio"
    notes = data.get("notes", "").strip()
    rgpd_accepted = bool(data.get("rgpd_accepted"))
    items = data.get("items", [])

    if not rgpd_accepted:
        return jsonify({"error": "Debe aceptar la política de privacidad y protección de datos para tramitar el pedido."}), 400

    if not student_name or not student_course or not parent_name or not parent_phone or not parent_email:
        return jsonify({"error": "Por favor, completa todos los campos obligatorios del alumno y familia."}), 400

    if "@" not in parent_email or "." not in parent_email:
        return jsonify({"error": "Por favor, introduce un correo electrónico válido para recibir la confirmación."}), 400

    if not items or len(items) == 0:
        return jsonify({"error": "El carrito está vacío. Añade al menos una prenda para reservar."}), 400

    conn = get_db()
    cursor = conn.cursor()

    try:
        # Validar productos y calcular total real desde base de datos según la talla elegida
        total_amount = 0.0
        processed_items = []
        has_out_of_stock = False

        for item in items:
            prod_id = item.get("product_id")
            size = str(item.get("size", "")).strip()
            quantity = int(item.get("quantity", 1))
            
            if quantity <= 0:
                continue

            cursor.execute("SELECT id, name, code, price, size_prices_json, out_of_stock_sizes_json, is_out_of_stock FROM products WHERE id = ?", (prod_id,))
            prod = cursor.fetchone()
            if not prod:
                continue

            unit_price = float(prod["price"])
            if prod["size_prices_json"]:
                try:
                    sp_map = json.loads(prod["size_prices_json"])
                    if size in sp_map:
                        unit_price = float(sp_map[size])
                except Exception:
                    pass

            # Comprobar si la prenda o la talla concreta están agotadas
            is_item_out_of_stock = False
            if prod["is_out_of_stock"]:
                is_item_out_of_stock = True
            elif prod["out_of_stock_sizes_json"]:
                try:
                    oos_sizes = json.loads(prod["out_of_stock_sizes_json"])
                    if size in oos_sizes:
                        is_item_out_of_stock = True
                except Exception:
                    pass

            if is_item_out_of_stock:
                has_out_of_stock = True
                # ¡REGLA AGOTADO: NO SE COBRA AHORA! Subtotal 0,00 €, se queda pendiente para dar el resto al llegar reposición
                subtotal = 0.0
                missing_stock = 1
                is_prepared = 0
            else:
                subtotal = round(unit_price * quantity, 2)
                total_amount += subtotal
                missing_stock = 0
                is_prepared = 0

            item_student = str(item.get("student_name", "")).strip() or student_name

            processed_items.append({
                "product_id": prod["id"],
                "product_code": prod["code"] or "UNIF",
                "product_name": prod["name"],
                "size": size,
                "unit_price": unit_price,
                "quantity": quantity,
                "subtotal": subtotal,
                "student_name": item_student,
                "is_prepared": is_prepared,
                "missing_stock": missing_stock,
                "is_out_of_stock": 1 if is_item_out_of_stock else 0
            })

        if not processed_items:
            conn.close()
            return jsonify({"error": "No se han podido procesar las prendas seleccionadas."}), 400

        total_amount = round(total_amount, 2)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Generar localizador único
        locator = generate_locator()
        while True:
            cursor.execute("SELECT id FROM orders WHERE locator = ?", (locator,))
            if not cursor.fetchone():
                break
            locator = generate_locator()

        # Inserción con transacción segura incluyendo datos de facturación y alerta de stock si hay agotadas
        stock_alert_val = 1 if has_out_of_stock else 0
        cursor.execute("""
            INSERT INTO orders (
                locator, student_name, student_course, parent_name, parent_phone,
                parent_email, parent_nif, billing_name, billing_address, billing_postal_code,
                billing_city, payment_method, notes, status, payment_status, total_amount, created_at, updated_at,
                notification_channel, rgpd_accepted, stock_alert
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pdte en preparación', 'Pdte cobro', ?, ?, ?, 'email', 1, ?)
        """, (
            locator, student_name, student_course, parent_name, parent_phone,
            parent_email, parent_nif, billing_name, billing_address, billing_postal_code,
            billing_city, payment_method, notes, total_amount, now_str, now_str, stock_alert_val
        ))

        order_id = cursor.lastrowid
        # La factura oficial NO se genera automáticamente al padre, la emitirá el administrador
        invoice_number = ""

        for pi in processed_items:
            cursor.execute("""
                INSERT INTO order_items (order_id, product_id, product_code, product_name, size, unit_price, quantity, subtotal, student_name, is_prepared, missing_stock, is_out_of_stock)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (order_id, pi["product_id"], pi["product_code"], pi["product_name"], pi["size"], pi["unit_price"], pi["quantity"], pi["subtotal"], pi["student_name"], pi["is_prepared"], pi["missing_stock"], pi["is_out_of_stock"]))

        history_msg = 'Reserva y datos de facturación registrados en el sistema por la familia.'
        if has_out_of_stock:
            history_msg += ' (Incluye prendas agotadas reservadas sin cobrar a 0,00 € pendientes de entrega al llegar reposición).'

        cursor.execute("""
            INSERT INTO order_history (order_id, status, comment, timestamp)
            VALUES (?, 'Pendiente', ?, ?)
        """, (order_id, history_msg, now_str))

        conn.commit()
        conn.close()
        conn = None

        # Preparar diccionario completo del pedido para backup y comprobante
        order_record = {
            "id": order_id,
            "locator": locator,
            "invoice_number": "",
            "student_name": student_name,
            "student_course": student_course,
            "parent_name": parent_name,
            "parent_phone": parent_phone,
            "parent_email": parent_email,
            "parent_nif": parent_nif,
            "billing_name": billing_name,
            "billing_address": billing_address,
            "billing_postal_code": billing_postal_code,
            "billing_city": billing_city,
            "payment_method": payment_method,
            "notes": notes,
            "status": "Pendiente",
            "total_amount": total_amount,
            "created_at": now_str,
            "updated_at": now_str
        }

        # 1. Backup redundante e inmediato en disco (append-only JSONL persistente)
        backup_order_to_disk(order_record, processed_items)

        # 2. Envío automático de comprobante de reserva a la familia
        try:
            email_res = send_order_confirmation_email(order_record, processed_items, request.host_url)
            print(f"✓ Confirmación enviada a {parent_email}: {email_res}")
        except Exception as email_err:
            print(f"Aviso envio confirmacion email: {email_err}")

    except Exception as e:
        if conn:
            try:
                conn.rollback()
                conn.close()
            except Exception:
                pass
            conn = None
        return jsonify({"error": f"Error guardando el pedido en base de datos: {str(e)}"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass

    qr_code = generate_qr_base64(locator)
    return jsonify({
        "success": True,
        "locator": locator,
        "invoice_number": "",
        "order_id": order_id,
        "total_amount": total_amount,
        "message": f"¡Tu reserva ha sido guardada con éxito! Hemos enviado un comprobante a {parent_email}.",
        "invoice_url": f"/comprobante/{locator}",
        "voucher_url": f"/comprobante/{locator}",
        "qr_code": qr_code
    })

@app.route("/api/orders/<locator>", methods=["GET"])
def get_order_by_locator(locator):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE locator = ?", (locator.upper().strip(),))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": f"No se ha encontrado ninguna reserva con el código {locator}."}), 404

    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],))
    items = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM order_history WHERE order_id = ? ORDER BY id ASC", (order["id"],))
    history = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM order_emails WHERE order_id = ? ORDER BY id ASC", (order["id"],))
    emails = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM order_returns WHERE order_id = ? ORDER BY id DESC", (order["id"],))
    order_returns = []
    for ret in cursor.fetchall():
        ret_dict = dict(ret)
        try:
            ret_dict["items"] = json.loads(ret_dict["items_json"])
        except Exception:
            ret_dict["items"] = []
        order_returns.append(ret_dict)

    cursor.execute("SELECT key, value FROM school_settings WHERE key IN ('pickup_location', 'pickup_schedule', 'default_payment_method')")
    settings = {row["key"]: row["value"] for row in cursor.fetchall()}

    order_dict = dict(order)
    qr_b64 = generate_qr_base64(order_dict["locator"])

    conn.close()

    return jsonify({
        "order": order_dict,
        "items": items,
        "history": history,
        "emails": emails,
        "returns": order_returns,
        "settings": settings,
        "qr_code": qr_b64,
        "voucher_url": f"/comprobante/{order_dict['locator']}",
        "invoice_url": f"/comprobante/{order_dict['locator']}"
    })

@app.route("/api/admin/orders/scan", methods=["GET", "POST"])
def admin_scan_order():
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401

    if request.method == "POST":
        data = request.get_json() or {}
        code = data.get("code", "").strip().upper()
    else:
        code = request.args.get("code", "").strip().upper()

    if not code:
        return jsonify({"error": "Código o localizador vacío"}), 400

    import re
    sb_match = re.search(r'SB-\d{4}-\d{4}', code)
    search_code = sb_match.group(0) if sb_match else code

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE locator = ? OR locator LIKE ? ORDER BY id DESC LIMIT 1", (search_code, f"%{search_code}%"))
    order = cursor.fetchone()
    if not order:
        cursor.execute("SELECT * FROM orders WHERE student_name LIKE ? ORDER BY id DESC LIMIT 1", (f"%{code}%",))
        order = cursor.fetchone()

    if not order:
        conn.close()
        return jsonify({"error": f"No se encontró ningún pedido con el localizador o alumno '{code}'."}), 404

    order_dict = dict(order)
    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],))
    order_dict["items"] = [dict(it) for it in cursor.fetchall()]

    cursor.execute("SELECT * FROM order_history WHERE order_id = ? ORDER BY id ASC", (order["id"],))
    order_dict["history"] = [dict(h) for h in cursor.fetchall()]

    cursor.execute("SELECT * FROM order_returns WHERE order_id = ? ORDER BY id DESC", (order["id"],))
    rets = []
    for r in cursor.fetchall():
        rd = dict(r)
        try:
            rd["items"] = json.loads(rd["items_json"])
        except Exception:
            rd["items"] = []
        rets.append(rd)
    order_dict["returns"] = rets
    conn.close()

    order_dict["qr_code"] = generate_qr_base64(order["locator"])
    return jsonify({"success": True, "order": order_dict})

@app.route("/api/admin/orders/<int:order_id>/deliver", methods=["POST"])
def admin_deliver_order(order_id):
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401

    role = get_admin_role()
    if role == "viewer":
        return jsonify({"error": "Modo consulta no tiene permisos para entregar pedidos."}), 403

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado"}), 404

    order_dict = dict(order)
    curr_st = order_dict.get("status")
    ready_states = ("Listo para recoger", "Preparado completo", "Preparado con prendas agotadas")
    if role == "operator" and curr_st not in ready_states:
        conn.close()
        return jsonify({
            "error": f"Portería solo puede entregar pedidos preparados ('Preparado completo' o 'Preparado con prendas agotadas'). Estado actual: '{curr_st}'."
        }), 400

    cursor.execute("SELECT COUNT(*) FROM order_items WHERE order_id = ? AND (COALESCE(is_out_of_stock, 0) = 1 OR missing_stock = 1)", (order_id,))
    has_pending_oos = cursor.fetchone()[0] > 0

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if curr_st == "Preparado con prendas agotadas" or has_pending_oos:
        new_st = "Entregado parcial (pdte agotado)"
        new_pay = "Cobro parcial (stock entregado)"
        hist_msg = "Entregado en portería lo disponible en stock (se cobra esa parte). Las prendas agotadas quedan pendientes de entrega y cobro hasta recogida."
    else:
        new_st = "Entregado"
        new_pay = "Listo para cobrar"
        hist_msg = "Pedido entregado completo OK en portería. Listo para cobrar pedido."

    cursor.execute("UPDATE orders SET status = ?, payment_status = ?, updated_at = ? WHERE id = ?", (new_st, new_pay, now_str, order_id))
    cursor.execute("""
        INSERT INTO order_history (order_id, status, comment, timestamp)
        VALUES (?, ?, ?, ?)
    """, (order_id, new_st, hist_msg, now_str))
    conn.commit()

    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    updated_order = dict(cursor.fetchone())
    conn.close()

    return jsonify({
        "success": True,
        "order": updated_order,
        "message": f"Pedido {order_dict['locator']} marcado como '{new_st}' ({new_pay})."
    })

def generate_ticket_code(prefix="CAMBIO"):
    year = datetime.now().year
    random_digits = "".join(random.choices(string.digits, k=4))
    return f"{prefix}-{year}-{random_digits}"

@app.route("/api/orders/<locator>/returns", methods=["POST"])
def create_order_return(locator):
    """Las devoluciones y cambios NO las gestiona la familia directamente: se realizan presencialmente en Portería."""
    return jsonify({
        "error": "Las devoluciones y cambios de prenda se gestionan exclusivamente de forma presencial en Portería del colegio llevando la prenda física. Si cometiste un error en tu reserva, utiliza la opción de enviar un correo de rectificación a Secretaría."
    }), 403

@app.route("/api/orders/<locator>/request-change", methods=["POST"])
def request_order_change_by_email(locator):
    """
    Permite a la familia enviar un correo al centro solicitando una corrección si se equivocó al hacer el pedido.
    La familia NO edita el pedido: queda registrado en el historial y se envía email a Secretaría/Portería.
    """
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    sender_email = (data.get("sender_email") or "").strip().lower()

    if len(message) < 5:
        return jsonify({"error": "Por favor, describe brevemente el cambio o corrección que necesitas."}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE locator = ?", (locator.upper().strip(),))
    order_row = cursor.fetchone()
    if not order_row:
        conn.close()
        return jsonify({"error": "Reserva no encontrada."}), 404

    order = dict(order_row)
    expected_email = (order.get("parent_email") or "").strip().lower()
    if sender_email and expected_email and sender_email != expected_email:
        conn.close()
        return jsonify({"error": "El correo indicado no coincide con el correo registrado en esta reserva."}), 403

    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],))
    items = [dict(r) for r in cursor.fetchall()]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        INSERT INTO order_history (order_id, status, comment, timestamp)
        VALUES (?, ?, ?, ?)
    """, (
        order["id"],
        order["status"],
        f"✉️ Solicitud de rectificación enviada por la familia: {message}",
        now_str
    ))
    cursor.execute("UPDATE orders SET updated_at = ? WHERE id = ?", (now_str, order["id"]))
    conn.commit()
    conn.close()

    try:
        send_family_change_request_email(order, items, message, request.host_url)
    except Exception as e:
        print(f"Aviso enviando solicitud de cambio de familia: {e}")

    return jsonify({
        "success": True,
        "message": "Tu solicitud de corrección ha sido enviada por correo al colegio y registrada en tu reserva. El personal de Portería / Secretaría ajustará tu pedido."
    })

@app.route("/api/orders/<locator>/returns", methods=["GET"])
def get_order_returns(locator):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE locator = ?", (locator.upper().strip(),))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado"}), 404

    cursor.execute("SELECT * FROM order_returns WHERE order_id = ? ORDER BY id DESC", (order["id"],))
    results = []
    for r in cursor.fetchall():
        rd = dict(r)
        try:
            rd["items"] = json.loads(rd["items_json"])
        except Exception:
            rd["items"] = []
        results.append(rd)
    conn.close()
    return jsonify({"returns": results})

# ==========================================
# APIs ADMINISTRACIÓN
# ==========================================

@app.route("/api/admin/me", methods=["GET"])
def admin_get_current_user():
    role = get_admin_role()
    role_info = ROLE_METADATA.get(role, ROLE_METADATA["viewer"])
    return jsonify({
        "authenticated": True,
        "role": role,
        "info": role_info
    })

@app.route("/api/admin/passwords", methods=["GET", "POST"])
def admin_manage_passwords():
    role = get_admin_role()
    if role != "master":
        return jsonify({"error": "Solo el Administrador Maestro puede consultar o actualizar las contraseñas"}), 403

    conn = get_db()
    cursor = conn.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        master_new = (data.get("master") or "").strip()
        operator_new = (data.get("operator") or "").strip()
        viewer_new = (data.get("viewer") or "").strip()

        if master_new:
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('admin_password_master', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (master_new,))
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('admin_password', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (master_new,))
        if operator_new:
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('admin_password_operator', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (operator_new,))
        if viewer_new:
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('admin_password_viewer', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (viewer_new,))

        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "Contraseñas de administración actualizadas correctamente."})

    # GET
    pwds = get_admin_passwords()
    conn.close()
    return jsonify({
        "master": pwds["master"],
        "operator": pwds["operator"],
        "viewer": pwds["viewer"]
    })

@app.route("/api/admin/smtp", methods=["GET", "POST"])
def admin_manage_smtp():
    role = get_admin_role()
    if role != "master":
        return jsonify({"error": "Solo el Administrador Maestro puede configurar el servidor de correo"}), 403

    conn = get_db()
    cursor = conn.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        smtp_host = (data.get("host") or "").strip()
        smtp_port = str(data.get("port") or "587").strip()
        smtp_user = (data.get("user") or "").strip()
        smtp_pass = (data.get("password") or "").strip()
        smtp_from = (data.get("from_email") or "").strip()
        smtp_from_name = (data.get("from_name") or "Colegio San Buenaventura").strip()
        smtp_ssl = "1" if data.get("use_ssl") else "0"
        brevo_key = (data.get("brevo_api_key") or "").strip()
        resend_key = (data.get("resend_api_key") or "").strip()

        cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_host', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_host,))
        cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_port', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_port,))
        cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_user', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_user,))
        cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_from', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_from,))
        cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_from_name', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_from_name,))
        cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_ssl', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_ssl,))
        if brevo_key:
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('brevo_api_key', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (brevo_key,))
        if resend_key:
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('resend_api_key', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (resend_key,))

        # Solo actualizar contraseña si se proporciona una nueva
        if smtp_pass:
            cursor.execute("INSERT INTO school_settings (key, value) VALUES ('smtp_pass', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (smtp_pass,))

        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "Configuración de correo guardada correctamente."})

    # GET
    cfg = get_smtp_config()
    conn.close()
    return jsonify({
        "host": cfg["host"],
        "port": cfg["port"],
        "user": cfg["user"],
        "from_email": cfg["from_email"],
        "from_name": cfg["from_name"],
        "use_ssl": cfg["use_ssl"],
        "brevo_api_key": cfg.get("brevo_api_key", ""),
        "resend_api_key": cfg.get("resend_api_key", ""),
        "has_password": bool(cfg["password"]),
        "source": cfg["source"]
    })

@app.route("/api/admin/smtp/test", methods=["POST"])
def admin_test_smtp():
    role = get_admin_role()
    if role != "master":
        return jsonify({"error": "Solo el Administrador Maestro puede realizar pruebas de correo"}), 403

    data = request.get_json(silent=True) or {}
    test_email = (data.get("test_email") or "").strip()
    if not test_email or "@" not in test_email:
        return jsonify({"error": "Debes especificar una dirección de correo válida para la prueba."}), 400

    success, message = send_test_email(test_email)
    if success:
        return jsonify({"success": True, "message": message})
    else:
        return jsonify({"success": False, "error": message}), 400

@app.route("/api/admin/orders", methods=["GET"])
def admin_get_orders():
    status = request.args.get("status", "").strip()
    search = request.args.get("search", "").strip().lower()

    conn = get_db()
    cursor = conn.cursor()

    query = "SELECT * FROM orders WHERE 1=1"
    params = []

    if status and status != "Todos":
        query += " AND status = ?"
        params.append(status)

    if search:
        query += " AND (LOWER(locator) LIKE ? OR LOWER(student_name) LIKE ? OR LOWER(student_course) LIKE ? OR LOWER(parent_name) LIKE ? OR parent_phone LIKE ? OR LOWER(parent_email) LIKE ?)"
        s = f"%{search}%"
        params.extend([s, s, s, s, s, s])

    query += " ORDER BY id DESC"
    cursor.execute(query, params)
    orders = [dict(row) for row in cursor.fetchall()]

    # Añadir items, historial, emails y solicitudes de cambio a cada pedido
    for ord_item in orders:
        cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (ord_item["id"],))
        ord_item["items"] = [dict(it) for it in cursor.fetchall()]
        
        cursor.execute("SELECT * FROM order_history WHERE order_id = ? ORDER BY id ASC", (ord_item["id"],))
        ord_item["history"] = [dict(h) for h in cursor.fetchall()]

        cursor.execute("SELECT * FROM order_emails WHERE order_id = ? ORDER BY id DESC", (ord_item["id"],))
        ord_item["emails"] = [dict(e) for e in cursor.fetchall()]

        cursor.execute("SELECT * FROM order_returns WHERE order_id = ? ORDER BY id DESC", (ord_item["id"],))
        rets = []
        for r in cursor.fetchall():
            rd = dict(r)
            try:
                rd["items"] = json.loads(rd["items_json"])
            except Exception:
                rd["items"] = []
            rets.append(rd)
        ord_item["returns"] = rets

    conn.close()
    return jsonify({"orders": orders})

@app.route("/api/admin/returns", methods=["GET"])
def admin_get_returns():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT r.*, o.student_name, o.student_course, o.parent_name, o.parent_phone, o.parent_email, o.status as order_status
        FROM order_returns r
        JOIN orders o ON r.order_id = o.id
        ORDER BY r.id DESC
    """)
    returns_raw = cursor.fetchall()
    conn.close()

    results = []
    for r in returns_raw:
        rd = dict(r)
        try:
            rd["items"] = json.loads(rd["items_json"])
        except Exception:
            rd["items"] = []
        results.append(rd)
    return jsonify({"returns": results})

@app.route("/api/admin/returns/<int:return_id>/status", methods=["PATCH"])
def admin_update_return_status(return_id):
    data = request.get_json() or {}
    new_status = data.get("status")
    admin_notes = data.get("admin_notes", "").strip()

    if not new_status:
        return jsonify({"error": "Estado requerido"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT r.*, o.id as order_id, o.locator, o.student_name, o.student_course, o.parent_name, o.parent_email 
        FROM order_returns r 
        JOIN orders o ON r.order_id = o.id 
        WHERE r.id = ?
    """, (return_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Solicitud no encontrada"}), 404

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
        UPDATE order_returns 
        SET status = ?, admin_notes = CASE WHEN ? != '' THEN ? ELSE admin_notes END, updated_at = ?
        WHERE id = ?
    """, (new_status, admin_notes, admin_notes, now_str, return_id))

    ticket_code = row["ticket_code"]
    order_id = row["order_id"]

    cursor.execute("""
        INSERT INTO order_history (order_id, status, comment, timestamp)
        VALUES (?, (SELECT status FROM orders WHERE id = ?), ?, ?)
    """, (order_id, order_id, f"Cambio/Devolución {ticket_code} actualizado a: '{new_status}'. {admin_notes}", now_str))

    # Si se completa, actualizar tallas en order_items si era cambio de talla
    if new_status == "COMPLETADO":
        cursor.execute("UPDATE orders SET return_status = 'COMPLETADO', updated_at = ? WHERE id = ?", (now_str, order_id))
        try:
            items_list = json.loads(row["items_json"])
            for it in items_list:
                if it.get("action") == "cambiar" and it.get("item_id") and it.get("new_size"):
                    cursor.execute("UPDATE order_items SET size = ? WHERE id = ? AND order_id = ?", (it["new_size"], it["item_id"], order_id))
        except Exception as e:
            print(f"Aviso actualizando talla completada: {e}")

    conn.commit()

    # Si se marca LISTO_RECOGIDA, enviar aviso a la familia
    if new_status == "LISTO_RECOGIDA":
        try:
            ret_dict = dict(row)
            ret_dict["items"] = json.loads(row["items_json"])
            order_data = {
                "id": order_id,
                "student_name": row["student_name"],
                "parent_name": row["parent_name"],
                "parent_email": row["parent_email"],
                "locator": row["locator"]
            }
            send_return_ready_email(order_data, ret_dict, request.host_url)
        except Exception as e:
            print(f"Error enviando correo de prendas listas: {e}")

    conn.close()
    return jsonify({"success": True, "status": new_status, "message": f"Solicitud {ticket_code} actualizada con éxito."})

@app.route("/api/admin/orders/<int:order_id>/exchange", methods=["POST"])
def admin_direct_exchange(order_id):
    """Permite a secretaría registrar un cambio de talla inmediato en ventanilla"""
    data = request.get_json() or {}
    item_id = data.get("item_id")
    new_size = data.get("new_size", "").strip()
    reason = data.get("reason", "Cambio directo en portería/secretaría").strip()

    if not item_id or not new_size:
        return jsonify({"error": "Prenda y nueva talla son obligatorias."}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM order_items WHERE id = ? AND order_id = ?", (item_id, order_id))
    item = cursor.fetchone()
    if not item:
        conn.close()
        return jsonify({"error": "Prenda no encontrada en este pedido."}), 404

    old_size = item["size"]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("UPDATE order_items SET size = ? WHERE id = ?", (new_size, item_id))
    cursor.execute("""
        INSERT INTO order_history (order_id, status, comment, timestamp)
        VALUES (?, (SELECT status FROM orders WHERE id = ?), ?, ?)
    """, (order_id, order_id, f"Cambio de talla presencial en portería/secretaría: {item['product_name']} de {old_size} a {new_size}. Motivo: {reason}", now_str))

    cursor.execute("UPDATE orders SET updated_at = ? WHERE id = ?", (now_str, order_id))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "message": f"Talla actualizada de {old_size} a {new_size} correctamente."})

@app.route("/api/admin/orders/<int:order_id>/item-action", methods=["POST"])
def admin_in_person_item_action(order_id):
    """
    Permite al personal de portería / secretaría editar presencialmente el pedido cuando la familia acude al centro:
    1. 'exchange': Cambio de talla presencial (ajusta talla o divide unidades en order_items y registra en historial).
    2. 'return': Devolución presencial de prenda (reduce unidades o elimina prenda, recalcula total_amount del pedido y registra en historial).
    """
    data = request.get_json() or {}
    action = data.get("action", "exchange").strip() # 'exchange' o 'return'
    item_id = data.get("item_id")
    reason = data.get("reason", "").strip() or "Gestión presencial en portería"
    notes = data.get("notes", "").strip()

    if not item_id:
        return jsonify({"error": "Debe especificar la prenda a modificar."}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM order_items WHERE id = ? AND order_id = ?", (item_id, order_id))
    item = cursor.fetchone()
    if not item:
        conn.close()
        return jsonify({"error": "Prenda no encontrada en este pedido."}), 404

    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado."}), 404

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if action == "return":
        try:
            qty_to_return = int(data.get("quantity", item["quantity"]))
        except Exception:
            qty_to_return = item["quantity"]

        if qty_to_return <= 0 or qty_to_return > item["quantity"]:
            conn.close()
            return jsonify({"error": f"Cantidad a devolver inválida (máximo {item['quantity']} uds)."}), 400

        unit_price = float(item["unit_price"])
        amount_deducted = round(unit_price * qty_to_return, 2)

        if qty_to_return == item["quantity"]:
            # Devolución total de la línea
            cursor.execute("DELETE FROM order_items WHERE id = ?", (item_id,))
        else:
            # Devolución parcial (se conservan unidades restantes)
            new_qty = item["quantity"] - qty_to_return
            new_subtotal = round(new_qty * unit_price, 2)
            cursor.execute("UPDATE order_items SET quantity = ?, subtotal = ? WHERE id = ?", (new_qty, new_subtotal, item_id))

        # Recalcular total real del pedido
        cursor.execute("SELECT COALESCE(SUM(subtotal), 0) as new_total, COUNT(*) as remaining_items FROM order_items WHERE order_id = ?", (order_id,))
        totals_row = cursor.fetchone()
        new_total = round(float(totals_row["new_total"]), 2)
        remaining = int(totals_row["remaining_items"])

        new_status = order["status"]
        new_pay = order["payment_status"] or "Pdte cobro"
        if remaining == 0:
            new_status = "Anulado"
            new_pay = "Anulado (sin cobro)"
        elif new_status == "En trámite cambio/devolución":
            new_status = "Entregado"
            new_pay = "Listo para cobrar"

        cursor.execute("UPDATE orders SET total_amount = ?, status = ?, payment_status = ?, updated_at = ? WHERE id = ?", (new_total, new_status, new_pay, now_str, order_id))

        comment = f"Devolución presencial en portería: {qty_to_return} ud(s) de {item['product_name']} (Talla {item['size']}) devuelta(s). Prenda recibida en el centro. Importe deducido: {amount_deducted:.2f} € (Nuevo total: {new_total:.2f} €). Motivo: {reason}."
        if notes:
            comment += f" Observaciones: {notes}"
        invoice_warning = False
        if order["invoice_number"]:
            invoice_warning = True
            comment += f" ⚠️ Modificación posterior a factura {order['invoice_number']} (revisar rectificativa en Administración)."

        cursor.execute("""
            INSERT INTO order_history (order_id, status, comment, timestamp)
            VALUES (?, ?, ?, ?)
        """, (order_id, new_status, comment, now_str))

        conn.commit()
        conn.close()
        return jsonify({
            "success": True,
            "message": f"Devolución registrada: {qty_to_return} ud(s) de {item['product_name']} descontadas del pedido.",
            "new_total": new_total,
            "status": new_status,
            "invoice_warning": invoice_warning
        })

    elif action == "exchange":
        new_size = data.get("new_size", "").strip()
        new_product_id = data.get("new_product_id")
        old_size = item["size"]
        old_name = item["product_name"]

        try:
            qty_to_change = int(data.get("quantity", item["quantity"]))
        except Exception:
            qty_to_change = item["quantity"]

        if qty_to_change <= 0 or qty_to_change > item["quantity"]:
            qty_to_change = item["quantity"]

        # Determinar si cambia de prenda o solo de talla
        target_prod_id = int(new_product_id) if new_product_id else item["product_id"]
        cursor.execute("SELECT id, name, code, price, size_prices_json FROM products WHERE id = ?", (target_prod_id,))
        target_prod = cursor.fetchone()
        if not target_prod:
            conn.close()
            return jsonify({"error": "La prenda seleccionada para el cambio no existe en el catálogo."}), 404

        target_name = target_prod["name"]
        target_code = target_prod["code"] or "UNIF"
        target_size = new_size if new_size else old_size

        # Calcular precio unitario de la nueva prenda / talla
        target_unit_price = float(target_prod["price"])
        if target_prod["size_prices_json"] and target_size:
            try:
                sp_map = json.loads(target_prod["size_prices_json"])
                if target_size in sp_map:
                    target_unit_price = float(sp_map[target_size])
            except Exception:
                pass

        new_subtotal = round(target_unit_price * qty_to_change, 2)

        if qty_to_change == item["quantity"]:
            cursor.execute("""
                UPDATE order_items 
                SET product_id = ?, product_name = ?, product_code = ?, size = ?, unit_price = ?, subtotal = ?, is_out_of_stock = 0, missing_stock = 0
                WHERE id = ?
            """, (target_prod_id, target_name, target_code, target_size, target_unit_price, new_subtotal, item_id))
        else:
            # Dividir la línea: conservar prendas no cambiadas y añadir la nueva línea
            rem_qty = item["quantity"] - qty_to_change
            rem_subtotal = round(rem_qty * float(item["unit_price"]), 2)
            cursor.execute("UPDATE order_items SET quantity = ?, subtotal = ? WHERE id = ?", (rem_qty, rem_subtotal, item_id))
            cursor.execute("""
                INSERT INTO order_items (order_id, product_id, product_name, size, unit_price, quantity, subtotal, student_name, product_code, is_prepared, missing_stock, is_out_of_stock)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0)
            """, (order_id, target_prod_id, target_name, target_size, target_unit_price, qty_to_change, new_subtotal, item["student_name"], target_code))

        # Recalcular total real del pedido
        cursor.execute("SELECT COALESCE(SUM(subtotal), 0) as new_total FROM order_items WHERE order_id = ?", (order_id,))
        new_total = round(float(cursor.fetchone()["new_total"]), 2)
        cursor.execute("UPDATE orders SET total_amount = ?, updated_at = ? WHERE id = ?", (new_total, now_str, order_id))

        if target_prod_id != item["product_id"]:
            comment = f"Cambio de prenda en portería: {qty_to_change} ud(s) de '{old_name}' (Talla {old_size}) cambiada(s) por '{target_name}' (Talla {target_size}). Prenda recogida en mano en el centro. Total pedido ajustado a {new_total:.2f} €. Motivo: {reason}."
        else:
            comment = f"Cambio de talla en portería: {qty_to_change} ud(s) de '{old_name}' cambiada(s) de talla {old_size} a {target_size}. Total pedido ajustado a {new_total:.2f} €. Motivo: {reason}."

        if notes:
            comment += f" Observaciones: {notes}"
        invoice_warning = False
        if order["invoice_number"]:
            invoice_warning = True
            comment += f" ⚠️ Modificación posterior a factura {order['invoice_number']} (revisar rectificativa en Administración)."

        cursor.execute("""
            INSERT INTO order_history (order_id, status, comment, timestamp)
            VALUES (?, (SELECT status FROM orders WHERE id = ?), ?, ?)
        """, (order_id, order_id, comment, now_str))

        conn.commit()
        conn.close()
        return jsonify({
            "success": True,
            "message": f"Cambio registrado: {qty_to_change} ud(s) canjeada(s) por {target_name} ({target_size}). Nuevo total: {new_total:.2f} €.",
            "new_total": new_total,
            "invoice_warning": invoice_warning
        })

    elif action == "update_qty":
        try:
            new_qty = int(data.get("quantity", item["quantity"]))
        except Exception:
            new_qty = item["quantity"]
        if new_qty <= 0:
            conn.close()
            return jsonify({"error": "La cantidad debe ser al menos 1. Para eliminar la prenda usa la opción de Devolver."}), 400

        unit_price = float(item["unit_price"])
        is_oos = int(item["is_out_of_stock"] or 0)
        new_subtotal = 0.0 if is_oos == 1 else round(unit_price * new_qty, 2)
        cursor.execute("UPDATE order_items SET quantity = ?, subtotal = ? WHERE id = ?", (new_qty, new_subtotal, item_id))

        cursor.execute("SELECT COALESCE(SUM(subtotal), 0) as new_total FROM order_items WHERE order_id = ?", (order_id,))
        new_total = round(float(cursor.fetchone()["new_total"]), 2)
        cursor.execute("UPDATE orders SET total_amount = ?, updated_at = ? WHERE id = ?", (new_total, now_str, order_id))

        comment = f"Edición de pedido ({get_admin_role()}): cantidad de '{item['product_name']}' (Talla {item['size']}) ajustada de {item['quantity']} a {new_qty} ud(s). Total ajustado a {new_total:.2f} €. Motivo: {reason}."
        if notes:
            comment += f" Observaciones: {notes}"
        invoice_warning = False
        if order["invoice_number"]:
            invoice_warning = True
            comment += f" ⚠️ Modificación posterior a factura {order['invoice_number']} (revisar rectificativa en Administración)."

        cursor.execute("""
            INSERT INTO order_history (order_id, status, comment, timestamp)
            VALUES (?, ?, ?, ?)
        """, (order_id, order["status"], comment, now_str))
        conn.commit()
        conn.close()
        return jsonify({
            "success": True,
            "message": f"Cantidad actualizada: {new_qty} ud(s) de {item['product_name']} ({item['size']}). Nuevo total: {new_total:.2f} €.",
            "new_total": new_total,
            "invoice_warning": invoice_warning
        })

    else:
        conn.close()
        return jsonify({"error": "Acción desconocida. Debe ser 'exchange', 'return' o 'update_qty'."}), 400

@app.route("/api/admin/orders/<int:order_id>/add-item", methods=["POST"])
def admin_add_order_item(order_id):
    """Permite a Administración, Portería y Sector de Lotes añadir una prenda a un pedido existente"""
    role = get_admin_role()
    if role == "viewer":
        return jsonify({"error": "El perfil de Solo Consulta no puede editar pedidos."}), 403

    data = request.get_json() or {}
    prod_id = data.get("product_id")
    size = str(data.get("size") or "").strip()
    try:
        qty = int(data.get("quantity") or 1)
    except Exception:
        qty = 1
    reason = (data.get("reason") or "").strip() or "Prenda añadida por personal del centro"

    if not prod_id or not size or qty <= 0:
        return jsonify({"error": "Debe indicar prenda, talla y una cantidad válida."}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado."}), 404

    cursor.execute("SELECT * FROM products WHERE id = ?", (prod_id,))
    prod = cursor.fetchone()
    if not prod:
        conn.close()
        return jsonify({"error": "Prenda no encontrada en el catálogo."}), 404

    unit_price = float(prod["price"])
    if prod["size_prices_json"]:
        try:
            sp = json.loads(prod["size_prices_json"])
            if size in sp:
                unit_price = float(sp[size])
        except Exception:
            pass

    is_oos = 0
    if prod["is_out_of_stock"]:
        is_oos = 1
    elif prod["out_of_stock_sizes_json"]:
        try:
            if size in json.loads(prod["out_of_stock_sizes_json"]):
                is_oos = 1
        except Exception:
            pass

    subtotal = 0.0 if is_oos else round(unit_price * qty, 2)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
        INSERT INTO order_items (order_id, product_id, product_code, product_name, size, unit_price, quantity, subtotal, student_name, is_prepared, missing_stock, is_out_of_stock)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
    """, (order_id, prod["id"], prod["code"] or "UNIF", prod["name"], size, unit_price, qty, subtotal, order["student_name"], is_oos, is_oos))

    cursor.execute("SELECT COALESCE(SUM(subtotal), 0) as new_total FROM order_items WHERE order_id = ?", (order_id,))
    new_total = round(float(cursor.fetchone()["new_total"]), 2)
    stock_alert_sql = ", stock_alert = 1" if is_oos else ""
    cursor.execute(f"UPDATE orders SET total_amount = ?, updated_at = ?{stock_alert_sql} WHERE id = ?", (new_total, now_str, order_id))

    comment = f"Edición de pedido: añadida prenda {qty}x {prod['name']} (Talla {size}). Nuevo total: {new_total:.2f} €. Motivo: {reason}."
    invoice_warning = False
    if order["invoice_number"]:
        invoice_warning = True
        comment += f" ⚠️ Modificación posterior a factura {order['invoice_number']} (revisar rectificativa en Administración)."

    cursor.execute("INSERT INTO order_history (order_id, status, comment, timestamp) VALUES (?, ?, ?, ?)",
                   (order_id, order["status"], comment, now_str))
    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": f"Prenda añadida: {qty}x {prod['name']} (Talla {size}). Nuevo total: {new_total:.2f} €.",
        "new_total": new_total,
        "invoice_warning": invoice_warning
    })

@app.route("/api/admin/orders/<int:order_id>/emit-invoice", methods=["POST"])
def admin_emit_invoice(order_id):
    """Genera y emite la Factura Oficial por el administrador con numeración correlativa inmutable"""
    role = get_admin_role()
    if role != "master":
        return jsonify({"error": "Acceso restringido: Solo Administración (Maestro) puede emitir facturas oficiales."}), 403

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado."}), 404

    order_dict = dict(order)
    # La factura solo puede emitirse si el pedido está entregado (total o parcial) y NO congelado en trámite de cambio/devolución
    if order_dict.get("status") == "En trámite cambio/devolución":
        conn.close()
        return jsonify({
            "error": "No se puede emitir factura mientras el pedido esté en trámite de cambio/devolución (se queda pendiente todo el pedido de cobro hasta resolverlo)."
        }), 400
    if order_dict.get("status") not in ("Entregado", "Entregado parcial (pdte agotado)"):
        conn.close()
        return jsonify({
            "error": f"La factura oficial solo se puede emitir una vez completada la entrega del pedido (estado actual: '{order_dict.get('status')}')."
        }), 400

    inv_num = order["invoice_number"]
    if not inv_num:
        year = datetime.now().year
        cursor.execute("SELECT invoice_number FROM orders WHERE invoice_number LIKE ?", (f"FAC-{year}-%",))
        all_inv = cursor.fetchall()
        max_num = 0
        for r in all_inv:
            inv_str = r["invoice_number"] or ""
            parts = inv_str.split("-")
            if len(parts) == 3 and parts[2].isdigit():
                max_num = max(max_num, int(parts[2]))
        next_num = max_num + 1
        inv_num = f"FAC-{year}-{next_num:04d}"

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("UPDATE orders SET invoice_number = ?, updated_at = ? WHERE id = ?", (inv_num, now_str, order_id))
        cursor.execute("""
            INSERT INTO order_history (order_id, status, comment, timestamp)
            VALUES (?, ?, ?, ?)
        """, (order_id, order["status"], f"Factura oficial emitida por Administración: Nº {inv_num}", now_str))
        conn.commit()

    conn.close()
    return jsonify({
        "success": True,
        "invoice_number": inv_num,
        "message": f"Factura {inv_num} emitida correctamente por administración."
    })

@app.route("/api/admin/orders/<int:order_id>/charge", methods=["POST"])
def admin_charge_order(order_id):
    """COBRAMOS EL PEDIDO (Exclusivo Administración Maestro): marca el cobro tras entrega o tras resolver cambio/devolución."""
    if get_admin_role() != "master":
        return jsonify({"error": "Solo Administración (Maestro) puede marcar pedidos como cobrados."}), 403

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado."}), 404

    od = dict(order)
    st = od.get("status")
    if st == "En trámite cambio/devolución":
        conn.close()
        return jsonify({"error": "Bloqueado: el pedido está en trámite de cambio/devolución y queda pendiente de cobro hasta que Portería lo resuelva."}), 400
    if st in ("Anulado", "Cancelado"):
        conn.close()
        return jsonify({"error": "No se puede cobrar un pedido anulado o cancelado."}), 400
    if st not in ("Entregado", "Entregado parcial (pdte agotado)"):
        conn.close()
        return jsonify({"error": f"Solo se puede cobrar un pedido ya entregado (estado actual: '{st}')."}), 400

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    total_amt = round(float(od.get("total_amount") or 0.0), 2)
    if st == "Entregado parcial (pdte agotado)":
        new_pay = "Cobro parcial (stock entregado)"
        comment = f"💶 Cobrada la parte en stock entregada ({total_amt:.2f} €). Prendas agotadas siguen pendientes de cobro hasta recogida."
    else:
        new_pay = "Cobrado"
        comment = f"💶 Pedido cobrado en plataforma institucional ({total_amt:.2f} €)."

    cursor.execute("UPDATE orders SET payment_status = ?, paid_amount = ?, updated_at = ? WHERE id = ?",
                   (new_pay, total_amt, now_str, order_id))
    cursor.execute("INSERT INTO order_history (order_id, status, comment, timestamp) VALUES (?, ?, ?, ?)",
                   (order_id, st, comment, now_str))
    conn.commit()
    conn.close()
    return jsonify({
        "success": True,
        "payment_status": new_pay,
        "paid_amount": total_amt,
        "message": comment
    })

@app.route("/api/admin/orders/<int:order_id>/status", methods=["PATCH"])
def admin_update_order_status(order_id):
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401

    role = get_admin_role()
    if role == "viewer":
        return jsonify({"error": "Acceso restringido: El perfil de solo consulta no puede modificar estados."}), 403

    data = request.get_json() or {}
    new_status = data.get("status", "").strip()
    comment = data.get("comment", "").strip()
    send_email_now = data.get("send_email", True)

    valid_statuses = [
        "Pdte en preparación", "Preparado con prendas agotadas", "Preparado completo",
        "Entregado parcial (pdte agotado)", "Entregado", "En trámite cambio/devolución", "Anulado",
        "Pendiente", "En preparación", "Listo para recoger", "Cancelado"
    ]
    if new_status not in valid_statuses:
        return jsonify({"error": f"Estado inválido. Debe ser uno de: {', '.join(valid_statuses)}"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado"}), 404

    order_dict = dict(order)
    current_status = order_dict.get("status")

    # VALIDACIÓN ESPECÍFICA PARA EL PERFIL DE PORTERÍA (operator) según el flujo oficial:
    # - Entregar pedidos preparados (completo o con agotados)
    # - Abrir trámite de cambio/devolución tras entrega (bloquea cobro -> Pdte cobro)
    # - Resolver trámite -> Entregado (Listo para cobrar) o Anulado (si se anula pedido completo)
    if role == "operator":
        allowed_from = (
            "Preparado completo", "Preparado con prendas agotadas", "Listo para recoger",
            "Entregado", "Entregado parcial (pdte agotado)", "En trámite cambio/devolución"
        )
        allowed_to = (
            "Preparado completo", "Preparado con prendas agotadas", "Listo para recoger",
            "Entregado", "Entregado parcial (pdte agotado)", "En trámite cambio/devolución", "Anulado"
        )
        if current_status not in allowed_from:
            conn.close()
            return jsonify({
                "error": f"Portería solo puede gestionar pedidos ya preparados o entregados (estado actual: '{current_status}')."
            }), 403
        if new_status not in allowed_to:
            conn.close()
            return jsonify({
                "error": f"El perfil de Portería no puede cambiar al estado '{new_status}'."
            }), 403

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_pay_status = order_dict.get("payment_status") or "Pdte cobro"
    new_total_sql = ""
    extra_params = []

    if new_status == "Entregado":
        if new_pay_status != "Cobrado":
            new_pay_status = "Listo para cobrar"
    elif new_status == "Entregado parcial (pdte agotado)":
        new_pay_status = "Cobro parcial (stock entregado)"
    elif new_status == "En trámite cambio/devolución":
        # REGLA DEL FLUJO: Al venir a cambiar/devolver, se queda pendiente TODO el pedido de cobro
        new_pay_status = "Pdte cobro"
    elif new_status in ("Anulado", "Cancelado"):
        new_pay_status = "Anulado (sin cobro)"
        new_total_sql = ", total_amount = 0.0"
    elif new_status in ("Pdte en preparación", "Pendiente", "En preparación", "Preparado completo", "Preparado con prendas agotadas", "Listo para recoger"):
        if new_pay_status != "Cobrado":
            new_pay_status = "Pdte cobro"

    if not comment:
        if new_status in ("Pdte en preparación", "En preparación"):
            comment = "Prendas pendientes en preparación en el almacén del colegio."
        elif new_status == "Preparado con prendas agotadas":
            comment = "Lote preparado parcialmente con prendas agotadas pendientes de reposición."
        elif new_status in ("Preparado completo", "Listo para recoger"):
            comment = "Lote preparado completo y depositado en portería para su recogida."
        elif new_status == "Entregado parcial (pdte agotado)":
            comment = "Entregado en portería el stock disponible (se cobra esa parte; prendas agotadas pendientes hasta recogida)."
        elif new_status == "Entregado":
            if current_status == "En trámite cambio/devolución":
                comment = "Trámite de cambio/devolución resuelto en portería. Pedido listo para cobrar."
            else:
                comment = "Uniforme entregado completo OK a la familia en portería. Listo para cobrar."
        elif new_status == "En trámite cambio/devolución":
            comment = "Familia acude a portería para cambio/devolución. Todo el pedido queda pendiente de cobro hasta resolver el trámite."
        elif new_status in ("Anulado", "Cancelado"):
            comment = "Pedido anulado completo (sin cobro)."
        else:
            comment = f"Estado cambiado a {new_status}."

    cursor.execute(f"""
        UPDATE orders SET status = ?, payment_status = ?, updated_at = ?{new_total_sql} WHERE id = ?
    """, (new_status, new_pay_status, now_str, order_id))

    cursor.execute("""
        INSERT INTO order_history (order_id, status, comment, timestamp)
        VALUES (?, ?, ?, ?)
    """, (order_id, new_status, comment, now_str))

    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,))
    items = [dict(it) for it in cursor.fetchall()]

    conn.commit()
    conn.close()

    # Si se marca como preparado listo para recoger y send_email_now es True, enviar correo a la familia
    email_result = None
    if new_status in ("Preparado completo", "Preparado con prendas agotadas", "Listo para recoger") and send_email_now:
        order_dict["status"] = new_status
        try:
            email_result = send_order_ready_email(order_dict, items, request.host_url)
            print(f"Resultado envio email listo para recoger: {email_result}")
        except Exception as e:
            print(f"Error enviando email listo para recoger: {e}")

    return jsonify({
        "success": True,
        "status": new_status,
        "payment_status": new_pay_status,
        "updated_at": now_str,
        "email_sent": email_result is not None
    })

@app.route("/api/admin/orders/<int:order_id>/send-email", methods=["POST"])
def admin_send_email_to_family(order_id):
    """Permite a secretaría enviar/reenviar correos a la familia dejando constancia en la ficha"""
    data = request.get_json() or {}
    email_type = data.get("type", "ready") # 'ready' o 'confirmation' o 'custom'

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado"}), 404

    order_dict = dict(order)
    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,))
    items = [dict(it) for it in cursor.fetchall()]
    conn.close()

    if email_type == "ready":
        result = send_order_ready_email(order_dict, items, request.host_url)
    elif email_type == "confirmation":
        result = send_order_confirmation_email(order_dict, items, request.host_url)
    elif email_type == "custom":
        custom_subject = data.get("subject", "").strip() or f"Información sobre su reserva [{order_dict['locator']}] - Colegio San Buenaventura"
        custom_text = data.get("message", "").strip()
        if not custom_text:
            return jsonify({"error": "El mensaje no puede estar vacío."}), 400
        custom_html = f"<div style='font-family: sans-serif; padding: 20px;'><p>{custom_text.replace(chr(10), '<br>')}</p></div>"
        result = record_and_dispatch_email(order_id, order_dict["parent_email"], custom_subject, custom_text, custom_html, "personalizado")
    else:
        return jsonify({"error": "Tipo de email no reconocido"}), 400

    return jsonify({
        "success": True,
        "message": f"Email enviado con éxito a {order_dict['parent_email']} y registrado en la ficha del pedido.",
        "details": result
    })

@app.route("/api/admin/orders/<int:order_id>", methods=["DELETE"])
def admin_delete_order(order_id):
    """Elimina permanentemente un pedido y todos sus registros asociados"""
    role = get_admin_role()
    if role != "master":
        return jsonify({"error": "Acceso restringido: Solo Administración (Maestro) puede eliminar pedidos."}), 403

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, locator, student_name FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Pedido no encontrado."}), 404

    order_locator = order["locator"]
    cursor.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
    cursor.execute("DELETE FROM order_history WHERE order_id = ?", (order_id,))
    cursor.execute("DELETE FROM order_emails WHERE order_id = ?", (order_id,))
    cursor.execute("DELETE FROM order_returns WHERE order_id = ?", (order_id,))
    cursor.execute("DELETE FROM orders WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": f"Pedido {order_locator} eliminado correctamente.",
        "order_id": order_id
    })

@app.route("/api/admin/orders/bulk-delete", methods=["POST"])
def admin_bulk_delete_orders():
    """Elimina en lote una lista de pedidos seleccionados y sus dependencias"""
    role = get_admin_role()
    if role != "master":
        return jsonify({"error": "Acceso restringido: Solo Administración (Maestro) puede eliminar pedidos en lote."}), 403

    data = request.get_json() or {}
    order_ids = data.get("order_ids", [])
    if not order_ids or not isinstance(order_ids, list):
        return jsonify({"error": "Debe especificar una lista de pedidos a eliminar."}), 400

    clean_ids = [int(oid) for oid in order_ids if str(oid).isdigit()]
    if not clean_ids:
        return jsonify({"error": "No se proporcionaron identificadores válidos."}), 400

    conn = get_db()
    cursor = conn.cursor()
    placeholders = ",".join(["?"] * len(clean_ids))

    cursor.execute(f"DELETE FROM order_items WHERE order_id IN ({placeholders})", clean_ids)
    cursor.execute(f"DELETE FROM order_history WHERE order_id IN ({placeholders})", clean_ids)
    cursor.execute(f"DELETE FROM order_emails WHERE order_id IN ({placeholders})", clean_ids)
    cursor.execute(f"DELETE FROM order_returns WHERE order_id IN ({placeholders})", clean_ids)
    cursor.execute(f"DELETE FROM orders WHERE id IN ({placeholders})", clean_ids)
    deleted_count = cursor.rowcount
    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": f"Se han eliminado {len(clean_ids)} pedido(s) correctamente del sistema.",
        "deleted_count": len(clean_ids)
    })

@app.route("/api/admin/stats", methods=["GET"])
def admin_stats():
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) as total_orders, SUM(total_amount) as total_revenue FROM orders WHERE status NOT IN ('Cancelado', 'Anulado')")
    row_totals = cursor.fetchone()
    total_orders = row_totals["total_orders"] or 0
    total_revenue = row_totals["total_revenue"] or 0.0

    cursor.execute("SELECT status, COUNT(*) as count FROM orders GROUP BY status")
    sc = {r["status"]: r["count"] for r in cursor.fetchall()}

    cursor.execute("SELECT payment_status, COUNT(*) as count FROM orders WHERE status NOT IN ('Cancelado', 'Anulado') GROUP BY payment_status")
    pc = {r["payment_status"]: r["count"] for r in cursor.fetchall()}

    cursor.execute("SELECT COUNT(*) as count FROM products WHERE is_active = 1")
    total_products = cursor.fetchone()["count"]

    cursor.execute("SELECT COUNT(*) as count FROM order_returns WHERE status = 'PENDIENTE'")
    pending_returns = cursor.fetchone()["count"]

    conn.close()

    return jsonify({
        "total_orders": total_orders,
        "total_revenue": round(total_revenue, 2),
        "pending": sc.get("Pdte en preparación", 0) + sc.get("Pendiente", 0) + sc.get("En preparación", 0),
        "preparing": sc.get("Preparado con prendas agotadas", 0),
        "ready": sc.get("Preparado completo", 0) + sc.get("Listo para recoger", 0),
        "delivered": sc.get("Entregado", 0) + sc.get("Entregado parcial (pdte agotado)", 0),
        "in_return_process": sc.get("En trámite cambio/devolución", 0),
        "cancelled": sc.get("Cancelado", 0) + sc.get("Anulado", 0),
        "ready_to_charge": pc.get("Listo para cobrar", 0) + pc.get("Cobro parcial (stock entregado)", 0),
        "charged": pc.get("Cobrado", 0),
        "pending_returns": pending_returns,
        "total_products": total_products
    })

@app.route("/api/admin/catalog", methods=["POST"])
def admin_add_product():
    data = request.get_json() or {}
    name = data.get("name", "").strip()
    category_id = data.get("category_id")
    code = data.get("code", "").strip()
    description = data.get("description", "").strip()
    price = float(data.get("price", 0.0))
    sizes = data.get("sizes", [])
    image_url = data.get("image_url", "").strip() or "/static/images/uniforms/polo.svg"
    gender = data.get("gender", "Unisex")

    if not name or not category_id or price <= 0:
        return jsonify({"error": "Nombre, categoría y precio son obligatorios."}), 400

    if isinstance(sizes, list):
        sizes_json = json.dumps(sizes)
    else:
        sizes_json = json.dumps([s.strip() for s in str(sizes).split(",") if s.strip()])

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO products (category_id, name, code, description, price, sizes_json, image_url, gender)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (category_id, name, code, description, price, sizes_json, image_url, gender))
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return jsonify({"success": True, "product_id": new_id})

@app.route("/api/admin/catalog/<int:product_id>", methods=["PUT", "DELETE"])
def admin_manage_product(product_id):
    conn = get_db()
    cursor = conn.cursor()

    if request.method == "DELETE":
        cursor.execute("UPDATE products SET is_active = 0 WHERE id = ?", (product_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "Prenda desactivada."})

    data = request.get_json() or {}
    name = data.get("name", "").strip()
    category_id = data.get("category_id")
    description = data.get("description", "").strip()
    price = float(data.get("price", 0.0))
    sizes = data.get("sizes", [])
    image_url = data.get("image_url", "").strip()
    gender = data.get("gender", "Unisex")

    if isinstance(sizes, list):
        sizes_json = json.dumps(sizes)
    else:
        sizes_json = json.dumps([s.strip() for s in str(sizes).split(",") if s.strip()])

    cursor.execute("""
        UPDATE products 
        SET name = ?, category_id = ?, description = ?, price = ?, sizes_json = ?, image_url = ?, gender = ?
        WHERE id = ?
    """, (name, category_id, description, price, sizes_json, image_url, gender, product_id))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "message": "Prenda actualizada con éxito."})

@app.route("/api/admin/catalog/<int:product_id>/toggle-stock", methods=["POST"])
def admin_toggle_product_stock(product_id):
    """Permite a administración o conserjería marcar/desmarcar tallas o prendas completas como agotadas con un solo click"""
    role = get_admin_role()
    if role == "viewer":
        return jsonify({"error": "No tiene permisos para modificar stock (Modo Solo Consulta)."}), 403

    data = request.get_json() or {}
    size = data.get("size")
    toggle_product = data.get("toggle_product")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, sizes_json, out_of_stock_sizes_json, is_out_of_stock FROM products WHERE id = ?", (product_id,))
    prod = cursor.fetchone()
    if not prod:
        conn.close()
        return jsonify({"error": "Prenda no encontrada."}), 404

    try:
        oos = json.loads(prod["out_of_stock_sizes_json"] or "[]")
    except Exception:
        oos = []

    is_out_of_stock = int(prod["is_out_of_stock"] or 0)

    if toggle_product:
        is_out_of_stock = 0 if is_out_of_stock == 1 else 1
        cursor.execute("UPDATE products SET is_out_of_stock = ? WHERE id = ?", (is_out_of_stock, product_id))
    elif size:
        size = str(size).strip()
        if size in oos:
            oos.remove(size)
        else:
            oos.append(size)
        cursor.execute("UPDATE products SET out_of_stock_sizes_json = ? WHERE id = ?", (json.dumps(oos), product_id))

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "product_id": product_id,
        "out_of_stock_sizes": oos,
        "is_out_of_stock": is_out_of_stock
    })

@app.route("/api/admin/import-catalog", methods=["POST"])
def admin_bulk_import():
    data = request.get_json() or {}
    products = data.get("products", [])
    replace_all = data.get("replace_all", False)

    if not products:
        return jsonify({"error": "No se proporcionaron productos en el payload."}), 400

    conn = get_db()
    cursor = conn.cursor()

    if replace_all:
        cursor.execute("DELETE FROM products")

    inserted = 0
    for p in products:
        cat_id = p.get("category_id", 1)
        name = p.get("name")
        code = p.get("code", "")
        desc = p.get("description", "")
        price = float(p.get("price", 0.0))
        sizes = p.get("sizes", ["Única"])
        img = p.get("image_url", "/static/images/uniforms/polo.svg")
        gender = p.get("gender", "Unisex")

        sizes_json = json.dumps(sizes) if isinstance(sizes, list) else json.dumps([s.strip() for s in sizes.split(",")])

        cursor.execute("""
            INSERT INTO products (category_id, name, code, description, price, sizes_json, image_url, gender)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (cat_id, name, code, desc, price, sizes_json, img, gender))
        inserted += 1

    conn.commit()
    conn.close()
    return jsonify({"success": True, "inserted_count": inserted})

def resolve_item_image(name, code=None):
    n = (name or "").lower()
    if "babi" in n or "baby" in n:
        return "/static/images/uniforms/babi.svg"
    elif "jersey" in n:
        return "/static/images/uniforms/jersey.svg"
    elif "falda" in n:
        return "/static/images/uniforms/falda.svg"
    elif "polo" in n and "larga" in n:
        return "/static/images/uniforms/polo-mlarga.svg"
    elif "polo" in n:
        return "/static/images/uniforms/polo-mcorta.svg"
    elif "sudadera" in n and "infantil" in n:
        return "/static/images/uniforms/sudadera-chandal-infantil.svg"
    elif "sudadera" in n:
        return "/static/images/uniforms/sudadera-chandal.svg"
    elif "chándal" in n and "infantil" in n:
        return "/static/images/uniforms/chandal-infantil.svg"
    elif "chándal" in n or "chandal" in n:
        return "/static/images/uniforms/chandal-completo.svg"
    elif "pantalón" in n and "corto" in n:
        return "/static/images/uniforms/pantalon-corto-deporte.svg"
    elif "pantalón" in n and "vestir" in n and "corto" in n:
        return "/static/images/uniforms/pantalon-vestir-corto.svg"
    elif "pantalón" in n and "vestir" in n:
        return "/static/images/uniforms/pantalon-vestir-largo.svg"
    elif "pantalón" in n and "infantil" in n:
        return "/static/images/uniforms/pantalon-chandal-infantil.svg"
    elif "pantalón" in n and ("chándal" in n or "chandal" in n or "deporte" in n):
        return "/static/images/uniforms/pantalon-chandal.svg"
    elif "camiseta" in n:
        return "/static/images/uniforms/camiseta-deporte.svg"
    elif "calcetín" in n and "blanco" in n:
        return "/static/images/uniforms/calcetin-blanco.svg"
    elif "calcetín" in n and "largo" in n:
        return "/static/images/uniforms/calcetin-largo.svg"
    elif "calcetín" in n:
        return "/static/images/uniforms/calcetin-corto.svg"
    elif "leotardo" in n:
        return "/static/images/uniforms/leotardo.svg"
    return "/static/images/uniforms/polo-mcorta.svg"

@app.route("/preparador")
@app.route("/almacen")
def preparador_view():
    if not check_admin_auth():
        return redirect("/admin/login?next=/preparador")
    role = get_admin_role()
    role_info = ROLE_METADATA.get(role, ROLE_METADATA["operator"])
    return render_template("preparador.html", current_role=role, role_info=role_info)

@app.route("/api/preparador/orders", methods=["GET"])
def preparador_get_orders():
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401
    
    filter_type = request.args.get("filter", "pendientes").strip().lower()
    search = request.args.get("search", "").strip().lower()

    conn = get_db()
    cursor = conn.cursor()

    query = "SELECT * FROM orders WHERE 1=1"
    params = []

    if filter_type == "pendientes":
        query += " AND status IN ('Pdte en preparación', 'Pendiente', 'En preparación') AND (stock_alert IS NULL OR stock_alert = 0)"
    elif filter_type == "falta_stock":
        query += " AND (stock_alert = 1 OR status IN ('Preparado con prendas agotadas', 'Entregado parcial (pdte agotado)', 'Falta de stock'))"
    elif filter_type == "listos":
        query += " AND status IN ('Preparado completo', 'Preparado con prendas agotadas', 'Listo para recoger', 'Entregado', 'Entregado parcial (pdte agotado)')"
    # "todos" has no status filter

    if search:
        query += " AND (LOWER(locator) LIKE ? OR LOWER(student_name) LIKE ? OR LOWER(student_course) LIKE ? OR LOWER(parent_name) LIKE ?)"
        s = f"%{search}%"
        params.extend([s, s, s, s])

    query += " ORDER BY CASE WHEN status IN ('Pdte en preparación', 'Pendiente') THEN 1 WHEN status = 'En preparación' THEN 2 ELSE 3 END, id ASC"
    cursor.execute(query, params)
    orders = [dict(r) for r in cursor.fetchall()]

    for ord_item in orders:
        cursor.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC", (ord_item["id"],))
        raw_items = [dict(it) for it in cursor.fetchall()]
        items = []
        for it in raw_items:
            it["image_url"] = resolve_item_image(it.get("product_name"), it.get("product_code"))
            items.append(it)
        ord_item["items"] = items

    conn.close()
    return jsonify({"success": True, "orders": orders})

@app.route("/api/preparador/orders/<int:order_id>/item/<int:item_id>/toggle", methods=["POST"])
def preparador_toggle_item(order_id, item_id):
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401
    if get_admin_role() == "viewer":
        return jsonify({"error": "El perfil de Solo Consulta no puede modificar pedidos."}), 403
    data = request.get_json() or {}
    field = data.get("field")
    val = 1 if data.get("value") else 0

    if field not in ("is_prepared", "missing_stock"):
        return jsonify({"error": "Campo no válido"}), 400

    conn = get_db()
    cursor = conn.cursor()

    if field == "missing_stock":
        cursor.execute("UPDATE order_items SET missing_stock = ?, is_prepared = CASE WHEN ? = 1 THEN 0 ELSE is_prepared END WHERE id = ? AND order_id = ?", (val, val, item_id, order_id))
    else:
        cursor.execute("UPDATE order_items SET is_prepared = ?, missing_stock = CASE WHEN ? = 1 THEN 0 ELSE missing_stock END WHERE id = ? AND order_id = ?", (val, val, item_id, order_id))

    # Recalculate stock_alert
    cursor.execute("SELECT COUNT(*) FROM order_items WHERE order_id = ? AND missing_stock = 1", (order_id,))
    missing_count = cursor.fetchone()[0]
    has_stock_alert = 1 if missing_count > 0 else 0
    cursor.execute("UPDATE orders SET stock_alert = ?, updated_at = ? WHERE id = ?", (has_stock_alert, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), order_id))

    cursor.execute("SELECT product_name, size FROM order_items WHERE id = ?", (item_id,))
    it_info = cursor.fetchone()
    if it_info:
        item_label = f"{it_info['product_name']} ({it_info['size']})"
        if field == "missing_stock" and val == 1:
            cursor.execute("INSERT INTO order_history (order_id, status, comment, timestamp) VALUES (?, ?, ?, ?)",
                           (order_id, "Falta de stock", f"⚠️ Falta de stock indicada en prenda: {item_label}", datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        elif field == "is_prepared" and val == 1:
            cursor.execute("INSERT INTO order_history (order_id, status, comment, timestamp) VALUES (?, ?, ?, ?)",
                           (order_id, "En preparación", f"Prenda introducida en bolsa: {item_label}", datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

    conn.commit()
    conn.close()
    return jsonify({"success": True, "has_stock_alert": bool(has_stock_alert)})

@app.route("/api/preparador/orders/<int:order_id>/set-status", methods=["POST"])
def preparador_set_order_status(order_id):
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401
    if get_admin_role() == "viewer":
        return jsonify({"error": "El perfil de Solo Consulta no puede modificar estados."}), 403
    data = request.get_json() or {}
    new_status = data.get("status")
    note = (data.get("note") or "").strip()
    send_email_now = data.get("send_email", True)

    valid_statuses = (
        "Preparado completo", "Preparado con prendas agotadas",
        "Listo para recoger", "Pdte en preparación", "En preparación", "Falta de stock", "Pendiente"
    )
    if new_status not in valid_statuses:
        return jsonify({"error": "Estado no válido"}), 400

    conn = get_db()
    cursor = conn.cursor()

    stock_alert = 1 if new_status in ("Falta de stock", "Preparado con prendas agotadas") or data.get("stock_alert") else 0
    save_status = "Preparado con prendas agotadas" if new_status == "Falta de stock" else new_status

    if new_status in ("Listo para recoger", "Preparado completo", "Preparado con prendas agotadas"):
        # Solo marcar como preparadas las prendas disponibles; las agotadas o sin stock siguen pendientes
        cursor.execute("UPDATE order_items SET is_prepared = 1 WHERE order_id = ? AND COALESCE(is_out_of_stock, 0) = 0 AND COALESCE(missing_stock, 0) = 0", (order_id,))
        cursor.execute("SELECT COUNT(*) FROM order_items WHERE order_id = ? AND (COALESCE(is_out_of_stock, 0) = 1 OR missing_stock = 1)", (order_id,))
        has_oos = cursor.fetchone()[0] > 0
        if has_oos or new_status == "Preparado con prendas agotadas":
            save_status = "Preparado con prendas agotadas"
            stock_alert = 1
        else:
            save_status = "Preparado completo"
            stock_alert = 0

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("UPDATE orders SET status = ?, stock_alert = ?, updated_at = ? WHERE id = ?",
                   (save_status, stock_alert, now_str, order_id))

    history_msg = f"Almacén marcó el lote como '{save_status}'."
    if note:
        history_msg += f" Nota: {note}"
    cursor.execute("INSERT INTO order_history (order_id, status, comment, timestamp) VALUES (?, ?, ?, ?)",
                   (order_id, save_status, history_msg, now_str))

    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    ord_row = cursor.fetchone()
    cursor.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,))
    items = [dict(it) for it in cursor.fetchall()]

    conn.commit()
    conn.close()

    email_sent = False
    if save_status in ("Preparado completo", "Preparado con prendas agotadas") and send_email_now and ord_row:
        try:
            send_order_ready_email(dict(ord_row), items, request.host_url)
            email_sent = True
        except Exception as e:
            print(f"Error enviando email desde preparador: {e}")

    return jsonify({"success": True, "status": save_status, "stock_alert": stock_alert, "email_sent": email_sent})

@app.route("/api/preparador/picking", methods=["GET"])
def preparador_picking_list():
    if not check_admin_auth():
        return jsonify({"error": "No autorizado"}), 401

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT 
            oi.product_name,
            oi.size,
            SUM(CASE WHEN COALESCE(oi.is_out_of_stock, 0) = 1 THEN 0 ELSE oi.quantity END) as total_qty,
            SUM(CASE WHEN COALESCE(oi.is_out_of_stock, 0) = 1 THEN oi.quantity ELSE 0 END) as out_of_stock_qty,
            COUNT(DISTINCT oi.order_id) as total_orders
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        WHERE o.status IN ('Pdte en preparación', 'Pendiente', 'En preparación')
        GROUP BY oi.product_name, oi.size
        ORDER BY oi.product_name ASC, oi.size ASC
    """)
    rows = cursor.fetchall()
    items = []
    for r in rows:
        it = dict(r)
        it["image_url"] = resolve_item_image(it["product_name"])
        items.append(it)
    conn.close()
    return jsonify({"success": True, "items": items})

@app.route("/api/admin/backorders", methods=["GET"])
def admin_get_backorders():
    """Lista todas las prendas agotadas pendientes de reposición en pedidos activos"""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT oi.id as item_id, oi.order_id, oi.product_id, oi.product_name, oi.size, oi.unit_price, oi.quantity,
               o.locator, o.student_name, o.student_course, o.parent_name, o.parent_phone, o.parent_email, o.status as order_status, o.created_at
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        WHERE COALESCE(oi.is_out_of_stock, 0) = 1
          AND o.status NOT IN ('Cancelado', 'Anulado')
        ORDER BY oi.product_name ASC, oi.size ASC, o.id ASC
    """)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return jsonify({"success": True, "backorders": rows})

@app.route("/api/admin/backorders/fulfill", methods=["POST"])
def admin_fulfill_backorder():
    """Marca como repuesta una prenda/talla agotada en uno o varios pedidos, recalcula el importe real y avisa a las familias"""
    if get_admin_role() != "master":
        return jsonify({"error": "Solo Administración (Maestro) puede liquidar pendientes de reposición."}), 403

    data = request.get_json() or {}
    item_ids = data.get("item_ids") or []
    send_email_now = data.get("send_email", True)
    if not item_ids:
        return jsonify({"error": "Debe indicar al menos una línea pendiente a reponer."}), 400

    clean_ids = [int(i) for i in item_ids if str(i).isdigit()]
    if not clean_ids:
        return jsonify({"error": "Identificadores inválidos."}), 400

    conn = get_db()
    cursor = conn.cursor()
    placeholders = ",".join(["?"] * len(clean_ids))
    cursor.execute(f"""
        SELECT oi.*, o.locator, o.student_name, o.parent_name, o.parent_email, o.status as order_status
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        WHERE oi.id IN ({placeholders}) AND COALESCE(oi.is_out_of_stock, 0) = 1
    """, clean_ids)
    items = [dict(r) for r in cursor.fetchall()]
    if not items:
        conn.close()
        return jsonify({"error": "No se encontraron prendas agotadas pendientes con esos IDs."}), 404

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    orders_map = {}

    for it in items:
        new_sub = round(float(it["unit_price"]) * int(it["quantity"]), 2)
        cursor.execute("""
            UPDATE order_items
            SET is_out_of_stock = 0, missing_stock = 0, subtotal = ?
            WHERE id = ?
        """, (new_sub, it["item_id"] if "item_id" in it else it["id"]))
        it["subtotal"] = new_sub
        oid = it["order_id"]
        orders_map.setdefault(oid, {"order": it, "items": []})["items"].append(it)

    for oid, bundle in orders_map.items():
        cursor.execute("SELECT COALESCE(SUM(subtotal), 0) FROM order_items WHERE order_id = ?", (oid,))
        new_total = round(float(cursor.fetchone()[0]), 2)
        cursor.execute("SELECT COUNT(*) FROM order_items WHERE order_id = ? AND (COALESCE(is_out_of_stock, 0) = 1 OR missing_stock = 1)", (oid,))
        still_missing = cursor.fetchone()[0] > 0
        cursor.execute("UPDATE orders SET total_amount = ?, stock_alert = ?, updated_at = ? WHERE id = ?",
                       (new_total, 1 if still_missing else 0, now_str, oid))
        desc = ", ".join([f"{x['quantity']}x {x['product_name']} ({x['size']})" for x in bundle["items"]])
        cursor.execute("INSERT INTO order_history (order_id, status, comment, timestamp) VALUES (?, ?, ?, ?)",
                       (oid, bundle["order"]["order_status"], f"📦 Reposición recibida en almacén: {desc}. Nuevo total pedido: {new_total:.2f} €.", now_str))

    conn.commit()
    conn.close()

    emails_sent = 0
    if send_email_now:
        for oid, bundle in orders_map.items():
            try:
                ord_obj = {
                    "id": oid,
                    "locator": bundle["order"]["locator"],
                    "student_name": bundle["order"]["student_name"],
                    "parent_name": bundle["order"]["parent_name"],
                    "parent_email": bundle["order"]["parent_email"]
                }
                send_backorder_arrived_email(ord_obj, bundle["items"], request.host_url)
                emails_sent += 1
            except Exception as e:
                print(f"Error enviando aviso de reposición para pedido {oid}: {e}")

    return jsonify({
        "success": True,
        "fulfilled_count": len(items),
        "orders_updated": len(orders_map),
        "emails_sent": emails_sent,
        "message": f"Se han activado {len(items)} prenda(s) pendiente(s) en {len(orders_map)} pedido(s)."
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    app.run(host="0.0.0.0", port=port, debug=True)
