import os
import html
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from database import get_db

EMAILS_DIR = os.path.join(os.path.dirname(__file__), "sent_emails")
os.makedirs(EMAILS_DIR, exist_ok=True)

def get_smtp_config():
    """
    Obtiene la configuración SMTP unificada.
    Prioridad:
    1. Base de datos (school_settings) si está configurado en el panel de administración.
    2. Variables de entorno (SMTP_HOST, SMTP_PORT, etc.).
    """
    config = {
        "host": "",
        "port": 587,
        "user": "",
        "password": "",
        "from_email": "",
        "from_name": "Colegio San Buenaventura",
        "use_ssl": False,
        "source": "none"
    }

    # 1. Intentar desde school_settings
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT key, value FROM school_settings WHERE key LIKE 'smtp_%' OR key LIKE '%api_key%'")
        db_settings = {row["key"]: row["value"] for row in cursor.fetchall()}
        conn.close()

        if db_settings.get("smtp_host"):
            config["host"] = (db_settings.get("smtp_host") or "").strip()
            config["port"] = int(db_settings.get("smtp_port") or 587)
            config["user"] = (db_settings.get("smtp_user") or "").strip()
            config["password"] = (db_settings.get("smtp_pass") or "").strip()
            config["from_email"] = (db_settings.get("smtp_from") or "").strip()
            config["from_name"] = (db_settings.get("smtp_from_name") or "Colegio San Buenaventura").strip()
            config["use_ssl"] = str(db_settings.get("smtp_ssl", "0")).lower() in ("1", "true", "yes")
            config["brevo_api_key"] = (db_settings.get("brevo_api_key") or "").strip()
            config["resend_api_key"] = (db_settings.get("resend_api_key") or "").strip()
            config["source"] = "db"
    except Exception as e:
        print(f"Error leyendo configuración SMTP de base de datos: {e}")

    # 2. Si no hay host en DB, recurrir a variables de entorno
    if not config["host"]:
        env_host = os.environ.get("SMTP_HOST", "").strip()
        if env_host:
            config["host"] = env_host
            config["port"] = int(os.environ.get("SMTP_PORT", 587))
            config["user"] = os.environ.get("SMTP_USER", "").strip()
            config["password"] = os.environ.get("SMTP_PASS", "").strip()
            config["from_email"] = os.environ.get("SMTP_FROM", "").strip()
            config["from_name"] = os.environ.get("SMTP_FROM_NAME", "Colegio San Buenaventura").strip()
            config["use_ssl"] = os.environ.get("SMTP_SSL", "0").lower() in ("1", "true", "yes")
            config["source"] = "env"

    if not config.get("brevo_api_key"):
        config["brevo_api_key"] = os.environ.get("BREVO_API_KEY", "").strip()
    if not config.get("resend_api_key"):
        config["resend_api_key"] = os.environ.get("RESEND_API_KEY", "").strip()

    # 3. Fallback a variables de entorno si aún no hay host configurado
    if not config["host"]:
        config["host"] = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
        config["port"] = int(os.environ.get("SMTP_PORT", 465))
        config["user"] = os.environ.get("SMTP_USER", "uniformes@sanbuenaventura.org").strip()
        config["password"] = os.environ.get("SMTP_PASS", "").strip()
        config["from_email"] = os.environ.get("SMTP_FROM", "uniformes@sanbuenaventura.org").strip()
        config["from_name"] = os.environ.get("SMTP_FROM_NAME", "Colegio San Buenaventura").strip()
        config["use_ssl"] = os.environ.get("SMTP_SSL", "1").lower() in ("1", "true", "yes")
        config["source"] = "env_fallback"

    if not config["from_email"]:
        config["from_email"] = config["user"] or "uniformes@sanbuenaventura.org"

    return config

def send_via_brevo_api(api_key, from_email, from_name, recipient, subject, body_text, body_html):
    import json
    import urllib.request
    try:
        url = "https://api.brevo.com/v3/smtp/email"
        headers = {
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        payload = {
            "sender": {"name": from_name, "email": from_email},
            "to": [{"email": recipient}],
            "subject": subject,
            "htmlContent": body_html,
            "textContent": body_text
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"✓ Email Brevo HTTP API enviado con éxito a {recipient}: '{subject}'")
            return True, "Enviado con éxito vía Brevo HTTP API (Puerto 443)"
    except Exception as e:
        err_msg = str(e)
        if hasattr(e, "read"):
            try:
                err_msg += f" - {e.read().decode('utf-8')}"
            except Exception:
                pass
        print(f"Aviso Brevo API: {err_msg}")
        return False, err_msg

def send_via_resend_api(api_key, from_email, from_name, recipient, subject, body_text, body_html):
    import json
    import urllib.request
    try:
        url = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "from": f"{from_name} <{from_email}>",
            "to": [recipient],
            "subject": subject,
            "html": body_html,
            "text": body_text
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"✓ Email Resend HTTP API enviado con éxito a {recipient}: '{subject}'")
            return True, "Enviado con éxito vía Resend HTTP API (Puerto 443)"
    except Exception as e:
        err_msg = str(e)
        if hasattr(e, "read"):
            try:
                err_msg += f" - {e.read().decode('utf-8')}"
            except Exception:
                pass
        print(f"Aviso Resend API: {err_msg}")
        return False, err_msg

def send_via_smtp(recipient, subject, body_text, body_html):
    """
    Envía un correo mediante API HTTP (puerto 443) o SMTP directo (puerto 465/587).
    """
    cfg = get_smtp_config()

    recipient = str(recipient).strip()
    if not recipient or "@" not in recipient:
        return False, f"Dirección de correo inválida: '{recipient}'"

    # 1. Si hay clave API HTTP (Brevo o Resend), usar HTTPS puerto 443 con fallback automático a SMTP
    last_api_err = ""
    if cfg.get("brevo_api_key"):
        ok, msg = send_via_brevo_api(cfg["brevo_api_key"], cfg["from_email"], cfg["from_name"], recipient, subject, body_text, body_html)
        if ok:
            return True, msg
        last_api_err = msg
    if cfg.get("resend_api_key"):
        ok, msg = send_via_resend_api(cfg["resend_api_key"], cfg["from_email"], cfg["from_name"], recipient, subject, body_text, body_html)
        if ok:
            return True, msg
        last_api_err = msg

    if not cfg["host"] or not cfg["password"]:
        return False, last_api_err or "Servidor SMTP no configurado (el correo queda registrado y archivado localmente)"

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{cfg['from_name']} <{cfg['from_email']}>"
        msg["To"] = recipient
        msg.attach(MIMEText(body_text, "plain", "utf-8"))
        msg.attach(MIMEText(body_html, "html", "utf-8"))

        if cfg["use_ssl"] or cfg["port"] == 465:
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=15)
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=15)
            server.ehlo()
            try:
                server.starttls()
                server.ehlo()
            except Exception as tls_err:
                print(f"Aviso STARTTLS: {tls_err}")

        if cfg["user"] and cfg["password"]:
            server.login(cfg["user"], cfg["password"])

        server.sendmail(cfg["from_email"], [recipient], msg.as_string())
        server.quit()
        print(f"✓ Email SMTP enviado con éxito a {recipient}: '{subject}'")
        return True, "Enviado con éxito vía servidor SMTP"
    except Exception as e:
        err_msg = str(e)
        print(f"Aviso SMTP: no se pudo enviar por red externa ({err_msg}). Queda archivado en la ficha.")
        return False, err_msg

def send_test_email(recipient):
    """
    Envía un correo de prueba de diagnóstico para verificar credenciales SMTP.
    """
    cfg = get_smtp_config()
    if not cfg["host"]:
        return False, "No hay ningún servidor SMTP configurado. Introduce el Host SMTP primero."

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    subject = "Prueba de Configuración de Correo - Colegio San Buenaventura"
    body_txt = (
        f"Paz y Bien.\n\n"
        f"Este es un correo de prueba enviado desde el sistema de uniformes escolares del Colegio San Buenaventura.\n\n"
        f"Servidor SMTP: {cfg['host']}:{cfg['port']}\n"
        f"Remitente: {cfg['from_email']}\n"
        f"Destinatario: {recipient}\n"
        f"Fecha y hora: {now_str}\n\n"
        f"Si has recibido este mensaje, los correos automáticos a las familias funcionarán correctamente."
    )
    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 24px;">
        <div style="max-width: 580px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px rgba(0,0,0,0.05);">
            <div style="background: linear-gradient(135deg, #002B66 0%, #005CB9 100%); padding: 24px 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 20px; font-weight: 800;">COLEGIO SAN BUENAVENTURA</h1>
                <p style="color: #FEEBC8; margin: 6px 0 0 0; font-size: 12px; font-weight: bold; letter-spacing: 1px;">TEST DE CONECTIVIDAD SMTP</p>
            </div>
            <div style="padding: 24px; color: #334155;">
                <h2 style="color: #059669; font-size: 18px; margin-top: 0;">✓ ¡Conexión SMTP Exitosa!</h2>
                <p style="font-size: 14px; line-height: 1.5; color: #475569;">
                    El servidor de correo electrónico está perfectamente vinculado al sistema de reservas de uniformes. A partir de ahora, cada familia recibirá automáticamente la confirmación y su localizador en cuanto complete un pedido.
                </p>
                <div style="background: #f1f5f9; border-radius: 8px; padding: 16px; font-size: 13px; margin: 20px 0;">
                    <div><strong>Servidor SMTP:</strong> <code>{cfg['host']}:{cfg['port']}</code></div>
                    <div style="margin-top: 6px;"><strong>Remitente configurado:</strong> <code>{cfg['from_email']}</code></div>
                    <div style="margin-top: 6px;"><strong>Destinatario de prueba:</strong> <code>{recipient}</code></div>
                    <div style="margin-top: 6px;"><strong>Fecha del test:</strong> {now_str}</div>
                </div>
            </div>
            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 14px; text-align: center; font-size: 11px; color: #94a3b8;">
                Colegio San Buenaventura • Calle El Greco, 16 • 28027 Madrid
            </div>
        </div>
    </body>
    </html>
    """

    return send_via_smtp(recipient, subject, body_txt, body_html)

def record_and_dispatch_email(order_id, recipient, subject, body_text, body_html, email_type):
    """
    Registra el email en la ficha del pedido (tabla order_emails e historial),
    guarda una copia física en el buzón local sent_emails/ y envía vía SMTP si está configurado.
    """
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_db()
    cursor = conn.cursor()

    # 1. Guardar en tabla order_emails para la ficha
    cursor.execute("""
        INSERT INTO order_emails (order_id, recipient_email, subject, body_text, email_type, sent_at, status)
        VALUES (?, ?, ?, ?, ?, ?, 'PENDIENTE')
    """, (order_id, recipient, subject, body_text, email_type, now_str))
    email_record_id = cursor.lastrowid

    # 2. Dejar constancia en el historial de la ficha
    cursor.execute("""
        INSERT INTO order_history (order_id, status, comment, timestamp)
        VALUES (?, (SELECT status FROM orders WHERE id = ?), ?, ?)
    """, (order_id, order_id, f"Email generado para la familia ({recipient}): '{subject}'", now_str))

    # Actualizar orders con último canal y fecha
    cursor.execute("""
        UPDATE orders SET notification_sent_at = ?, notification_channel = 'email' WHERE id = ?
    """, (now_str, order_id))

    conn.commit()
    conn.close()

    # 3. Guardar copia física del archivo de email en disco
    safe_filename = f"{now_str.replace(':', '-').replace(' ', '_')}_{email_type}_{order_id}.html"
    file_path = os.path.join(EMAILS_DIR, safe_filename)
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(f"<!-- RECIPIENT: {recipient} | SUBJECT: {subject} | DATE: {now_str} -->\n" + body_html)
    except Exception as e:
        print(f"Error archivando copia del email: {e}")

    # 4. Intento de envío SMTP
    smtp_success, smtp_msg = send_via_smtp(recipient, subject, body_text, body_html)

    # 5. Actualizar estado definitivo en base de datos
    status_label = "ENVIADO_SMTP" if smtp_success else f"LOCAL ({smtp_msg[:45]})"
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("UPDATE order_emails SET status = ? WHERE id = ?", (status_label, email_record_id))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Error actualizando estado email: {e}")

    return {
        "status": status_label,
        "recipient": recipient,
        "subject": subject,
        "sent_at": now_str,
        "smtp_success": smtp_success,
        "archive_file": safe_filename
    }

def send_order_confirmation_email(order, items, base_url="http://localhost:5050/"):
    """
    Envía y registra el email de confirmación automática en cuanto la familia realiza la reserva.
    """
    locator = order["locator"]
    student = order["student_name"]
    course = order["student_course"]
    parent = order["parent_name"]
    total = f"{order['total_amount']:.2f} €"
    invoice_url = f"{base_url.rstrip('/')}/factura/{locator}"
    tracking_url = f"{base_url.rstrip('/')}/?locator={locator}"

    # Construir listado de prendas en texto y HTML
    items_text = ""
    items_html_rows = ""
    has_oos_in_email = False
    for it in items:
        is_oos = bool(it.get('is_out_of_stock') or it.get('missing_stock') or float(it.get('subtotal', 0)) == 0)
        if is_oos:
            has_oos_in_email = True
            sub = "0,00 € (Agotado - Pendiente de reposición)"
            name_display = f"{it['product_name']} <span style='background:#fef3c7;color:#92400e;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:bold;margin-left:4px;'>⚠️ AGOTADO</span>"
        else:
            sub = f"{it['subtotal']:.2f} €"
            name_display = it['product_name']

        items_text += f"- {it['product_name']} (Talla: {it['size']}) x{it['quantity']} = {sub}\n"
        items_html_rows += f"""
        <tr style="border-bottom: 1px solid #e2e8f0;">
            <td style="padding: 10px 8px; font-weight: 600; color: #1e293b;">{name_display}</td>
            <td style="padding: 10px 8px; text-align: center; color: #475569;"><span style="background: #f1f5f9; padding: 2px 8px; border-radius: 4px; font-family: monospace;">{it['size']}</span></td>
            <td style="padding: 10px 8px; text-align: center; color: #475569;">{it['quantity']}</td>
            <td style="padding: 10px 8px; text-align: right; font-weight: bold; color: #0f172a;">{sub}</td>
        </tr>
        """

    subject = f"Comprobante de Reserva de Uniformes [{locator}] - Colegio San Buenaventura"

    oos_note_text = ""
    if has_oos_in_email:
        oos_note_text = "\n* NOTA SOBRE PRENDAS AGOTADAS: Las prendas agotadas se reservan sin cobrar (0,00 €) y se entregarán en cuanto el colegio reciba el nuevo stock del taller.\n"

    body_text = f"""Paz y Bien.

Estimada familia de {student} ({parent}):

Le confirmamos que hemos recibido correctamente su solicitud de reserva de uniformes escolares para el curso {course}.

LOCALIZADOR DE RESERVA: {locator}
FECHA: {order['created_at']}
FORMA DE COBRO: Recibo Escolar (cargo domiciliado en cuenta habitual del colegio)
PUNTO DE RECOGIDA: Portería del Colegio (C/ El Greco, 16)

PRENDAS RESERVADAS:
{items_text}
TOTAL A COBRAR EN RECIBO: {total}
{oos_note_text}
ESTADO ACTUAL: PENDIENTE DE PREPARACIÓN
En cuanto el personal de portería y almacén prepare su paquete, le enviaremos un nuevo correo indicándole que ya puede pasar a recogerlo por portería.

Puede consultar su reserva y comprobante en cualquier momento en el siguiente enlace:
{tracking_url}

Si necesita Factura Oficial para su empresa o declaración, Secretaría se la emitirá a petición de la familia.

Atentamente,
Portería y Almacén de Uniformes
Colegio San Buenaventura
"""

    oos_alert_html = ""
    if has_oos_in_email:
        oos_alert_html = """
        <div style="background: #fef3c7; border: 1px solid #fcd34d; border-radius: 8px; padding: 12px 14px; margin-bottom: 16px; font-size: 12px; color: #92400e; line-height: 1.4;">
            <strong>⚠️ Prendas agotadas reservadas:</strong> Las prendas marcadas como <em>Agotadas</em> no han sido cobradas en este recibo (<strong>0,00 €</strong>). Quedan reservadas y el colegio las entregará en portería al recibir la reposición del taller.
        </div>
        """

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 20px; color: #334155;">
            <div style="background: linear-gradient(135deg, #002B66 0%, #005CB9 100%); padding: 26px 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 21px; font-weight: 800; letter-spacing: 1px;">COLEGIO SAN BUENAVENTURA</h1>
                <p style="color: #FEEBC8; margin: 6px 0 0 0; font-size: 12px; font-weight: bold; letter-spacing: 2px;">RESERVA OFICIAL DE UNIFORMIDAD ESCOLAR</p>
            </div>
            
            <div style="padding: 24px;">
                <p style="font-size: 15px; margin-top: 0;"><strong>Paz y Bien.</strong></p>
                <p style="font-size: 14px; line-height: 1.5; color: #475569;">
                    Estimada familia de <strong>{student}</strong>: hemos recibido correctamente su reserva de uniformes escolares para el curso <strong>{course}</strong>.
                </p>

                <div style="background: #f1f5f9; border-left: 4px solid #1b365d; padding: 14px 16px; border-radius: 6px; margin: 20px 0;">
                    <span style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: bold; display: block;">Localizador de su Pedido</span>
                    <span style="font-size: 22px; font-weight: 900; color: #1b365d; font-family: monospace;">{locator}</span>
                </div>

                <h3 style="font-size: 14px; text-transform: uppercase; letter-spacing: 0.5px; color: #0f172a; margin-bottom: 10px; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px;">Prendas Solicitadas</h3>
                <table style="width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 16px;">
                    <thead>
                        <tr style="background: #f8fafc; color: #64748b; font-size: 11px; text-align: left; text-transform: uppercase;">
                            <th style="padding: 8px;">Prenda</th>
                            <th style="padding: 8px; text-align: center;">Talla</th>
                            <th style="padding: 8px; text-align: center;">Uds.</th>
                            <th style="padding: 8px; text-align: right;">Subtotal</th>
                        </tr>
                    </thead>
                    <tbody>
                        {items_html_rows}
                    </tbody>
                    <tfoot>
                        <tr>
                            <td colspan="3" style="padding: 12px 8px; text-align: right; font-weight: bold; font-size: 14px; color: #0f172a;">TOTAL:</td>
                            <td style="padding: 12px 8px; text-align: right; font-weight: 900; font-size: 16px; color: #1b365d;">{total}</td>
                        </tr>
                    </tfoot>
                </table>

                {oos_alert_html}

                <div style="text-align: center; margin: 25px 0;">
                    <a href="{tracking_url}" style="background-color: #002B66; color: #ffffff; padding: 12px 24px; text-decoration: none; border-radius: 8px; font-weight: bold; font-size: 13px; display: inline-block;">
                        📄 Consultar Comprobante de Reserva
                    </a>
                </div>

                <div style="background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px; padding: 12px 16px; font-size: 12px; color: #1e3a8a; line-height: 1.5;">
                    <strong>ℹ️ Información de cobro y entrega:</strong><br>
                    • <strong>Forma de cobro:</strong> El importe se cargará directamente mediante <strong>Recibo Escolar</strong> tras la entrega del uniforme.<br>
                    • <strong>Factura Oficial:</strong> Si necesita factura con desglose fiscal específico, Administración se la facilitará una vez completado el pago y la entrega en portería.<br>
                    • <strong>Punto de recogida:</strong> <strong>Portería del Colegio</strong> (C/ El Greco, 16) una vez reciba el aviso de pedido preparado.
                </div>
            </div>

            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px; text-align: center; font-size: 11px; color: #94a3b8;">
                Colegio San Buenaventura • Calle El Greco, 16 • Madrid<br>
                uniformes@sanbuenaventura.org
            </div>
        </div>
    </body>
    </html>
    """

    return record_and_dispatch_email(order["id"], order["parent_email"], subject, body_text, body_html, "confirmacion_reserva")

def send_order_ready_email(order, items, base_url="http://localhost:5050/"):
    """
    Envía y registra el aviso por correo cuando el pedido está LISTO PARA RECOGER.
    """
    locator = order["locator"]
    student = order["student_name"]
    course = order["student_course"]
    parent = order["parent_name"]
    total = f"{order['total_amount']:.2f} €"
    voucher_url = f"{base_url.rstrip('/')}/comprobante/{locator}"

    subject = f"¡Tu uniforme está LISTO PARA RECOGER! [{locator}] - Colegio San Buenaventura"

    body_text = f"""Paz y Bien.

Estimada familia de {student} ({parent}):

Le informamos desde el Colegio San Buenaventura de que su reserva de uniformes con localizador {locator} ya se encuentra empaquetada y LISTA PARA RECOGER.

DATOS DE RECOGIDA:
- Alumno/a: {student} ({course})
- Localizador: {locator}
- Punto de recogida: Portería del Colegio (C/ El Greco, 16)
- Horario de portería: Lunes a Viernes de 08:00 a 18:30
- Importe de la reserva: {total} (se carga directamente por Recibo Escolar)

Por favor, indique su código localizador ({locator}) en portería para retirar las prendas. Puede consultar su comprobante de reserva aquí:
{voucher_url}

Atentamente,
Portería y Almacén de Uniformes
Colegio San Buenaventura
"""

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 20px; color: #334155;">
        <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px rgba(0,0,0,0.05);">
            <div style="background: linear-gradient(135deg, #002B66 0%, #005CB9 100%); padding: 26px 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 21px; font-weight: 800; letter-spacing: 1px;">COLEGIO SAN BUENAVENTURA</h1>
                <p style="color: #FEEBC8; margin: 6px 0 0 0; font-size: 13px; font-weight: bold; letter-spacing: 1px;">✓ ¡UNIFORME LISTO PARA RECOGER!</p>
            </div>
            
            <div style="padding: 24px;">
                <p style="font-size: 15px; margin-top: 0;"><strong>Paz y Bien.</strong></p>
                <p style="font-size: 14px; line-height: 1.5; color: #475569;">
                    Estimada familia de <strong>{student}</strong>: su uniforme escolar ya ha sido empaquetado y preparado en el almacén del colegio. Ya puede pasar a retirarlo.
                </p>

                <div style="background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 16px; margin: 20px 0;">
                    <div style="font-size: 11px; text-transform: uppercase; color: #047857; font-weight: bold;">Localizador de Recogida:</div>
                    <div style="font-size: 24px; font-weight: 900; color: #065f46; font-family: monospace; margin: 4px 0 10px 0;">{locator}</div>
                    
                    <ul style="margin: 0; padding-left: 18px; font-size: 13px; color: #064e3b; line-height: 1.6;">
                        <li><strong>Punto de recogida:</strong> Portería del Colegio San Buenaventura (C/ El Greco, 16)</li>
                        <li><strong>Horario:</strong> Lunes a Viernes de 08:00 a 18:30</li>
                        <li><strong>Cobro:</strong> {total} (cargado directamente por Recibo Escolar tras la entrega)</li>
                    </ul>
                </div>

                <div style="text-align: center; margin: 25px 0;">
                    <a href="{voucher_url}" style="background-color: #065f46; color: #ffffff; padding: 12px 24px; text-decoration: none; border-radius: 8px; font-weight: bold; font-size: 13px; display: inline-block;">
                        📄 Consultar Comprobante de Reserva
                    </a>
                </div>

                <p style="font-size: 12px; color: #64748b; line-height: 1.5;">
                    * Recuerde que dispone de 15 días tras la recogida para cualquier cambio de talla, conservando las prendas con su etiqueta original y sin marcar.
                </p>
            </div>

            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px; text-align: center; font-size: 11px; color: #94a3b8;">
                Colegio San Buenaventura • Calle San Buenaventura, s/n • Madrid<br>
                uniformes@sanbuenaventura.org
            </div>
        </div>
    </body>
    </html>
    """

    return record_and_dispatch_email(order["id"], order["parent_email"], subject, body_text, body_html, "listo_para_recoger")


def send_return_request_received_email(order, return_record, base_url="http://localhost:5050/"):
    """
    Notifica a la familia de que su solicitud de cambio de talla o devolución ha sido registrada.
    """
    ticket = return_record["ticket_code"]
    student = order["student_name"]
    parent = order["parent_name"]
    subject = f"Solicitud de Cambio/Devolución recibida [{ticket}] - Colegio San Buenaventura"
    tracking_url = f"{base_url.rstrip('/')}/?locator={order['locator']}"

    items_list = return_record.get("items", [])
    items_desc = ""
    for it in items_list:
        action_txt = f"Cambiar a talla {it.get('new_size')}" if it.get("action") == "cambiar" else "Devolver prenda"
        items_desc += f"- {it.get('product_name')} (Talla actual: {it.get('current_size')} -> {action_txt})\n"

    body_text = f"""Paz y Bien.

Estimada familia de {student} ({parent}):

Hemos recibido correctamente su solicitud de cambio de talla / devolución para el pedido {order['locator']}.

Referencia de solicitud: {ticket}

PRENDAS INDICADAS:
{items_desc}

MOTIVO / NOTAS: {return_record.get('reason', 'N/D')}

¿CUÁL ES EL SIGUIENTE PASO?
1. Portería / Almacén verificará la disponibilidad de las nuevas tallas y preparará las prendas de cambio.
2. Le enviaremos un nuevo correo en cuanto las nuevas tallas estén preparadas en portería.
3. Al acudir a realizar el cambio, recuerde traer las prendas anteriores con su etiqueta original intacta, sin lavar y sin marcar con nombre.

Puede consultar el estado de su solicitud en cualquier momento en:
{tracking_url}

Atentamente,
Portería y Almacén de Uniformes
Colegio San Buenaventura
"""

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 20px; color: #334155;">
        <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px rgba(0,0,0,0.05);">
            <div style="background: linear-gradient(135deg, #002B66 0%, #005CB9 100%); padding: 24px 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 20px; font-weight: 800;">COLEGIO SAN BUENAVENTURA</h1>
                <p style="color: #FEEBC8; margin: 6px 0 0 0; font-size: 13px; font-weight: bold;">🔄 SOLICITUD DE CAMBIO / DEVOLUCIÓN REGISTRADA</p>
            </div>
            
            <div style="padding: 24px;">
                <p style="font-size: 15px; margin-top: 0;"><strong>Paz y Bien.</strong></p>
                <p style="font-size: 14px; line-height: 1.5; color: #475569;">
                    Estimada familia de <strong>{student}</strong>: hemos recibido su solicitud de cambio de talla / devolución asociada al pedido <strong>{order['locator']}</strong>.
                </p>

                <div style="background: #f1f5f9; border-left: 4px solid #005CB9; padding: 14px 16px; margin: 18px 0; border-radius: 6px;">
                    <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: bold;">Código de Gestión de Cambio:</div>
                    <div style="font-size: 20px; font-weight: 900; color: #002B66; font-family: monospace;">{ticket}</div>
                </div>

                <div style="background: #fffbeb; border: 1px solid #fef3c7; border-radius: 8px; padding: 14px; margin: 18px 0;">
                    <p style="margin: 0 0 8px 0; font-size: 13px; font-weight: bold; color: #92400e;">⚠️ IMPORTANTE PARA EL CANJE EN PORTERÍA:</p>
                    <ul style="margin: 0; padding-left: 18px; font-size: 12px; color: #78350f; line-height: 1.5;">
                        <li>Las prendas devueltas deben conservar su <strong>etiqueta de fábrica original intacta</strong>.</li>
                        <li>Las prendas no deben haber sido lavadas, estrenadas ni marcadas con el nombre del alumno.</li>
                        <li>Plazo oficial de prueba y cambios: <strong>15 días</strong> desde la recogida del pedido original.</li>
                    </ul>
                </div>

                <p style="font-size: 13px; color: #475569; line-height: 1.5;">
                    En cuanto nuestro personal prepare las nuevas tallas en el almacén del colegio, recibirá una nueva notificación para pasar a realizar el canje en portería.
                </p>
            </div>

            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px; text-align: center; font-size: 11px; color: #94a3b8;">
                Colegio San Buenaventura • Calle El Greco, 16 • Madrid • administracion@sanbuenaventura.org
            </div>
        </div>
    </body>
    </html>
    """

    return record_and_dispatch_email(order["id"], order["parent_email"], subject, body_text, body_html, "cambio_solicitado")


def send_return_ready_email(order, return_record, base_url="http://localhost:5050/"):
    """
    Notifica a la familia de que sus nuevas tallas están LISTAS para ser canjeadas en secretaría.
    """
    ticket = return_record["ticket_code"]
    student = order["student_name"]
    parent = order["parent_name"]
    subject = f"¡Tus NUEVAS TALLAS de cambio están LISTAS! [{ticket}] - Colegio San Buenaventura"

    body_text = f"""Paz y Bien.

Estimada familia de {student} ({parent}):

Le informamos de que las nuevas prendas de su solicitud de cambio ({ticket}) ya se encuentran preparadas en Portería del Colegio.

Ya puede pasar a recogerlas en horario habitual de portería (Lunes a Viernes de 08:00 a 18:30).

RECUERDE LLEVAR:
- El código de cambio: {ticket}
- Las prendas a sustituir o devolver con su etiqueta original y sin marcar.

Atentamente,
Portería y Almacén de Uniformes
Colegio San Buenaventura
"""

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 20px; color: #334155;">
        <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px rgba(0,0,0,0.05);">
            <div style="background: linear-gradient(135deg, #065f46 0%, #059669 100%); padding: 24px 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 20px; font-weight: 800;">COLEGIO SAN BUENAVENTURA</h1>
                <p style="color: #d1fae5; margin: 6px 0 0 0; font-size: 13px; font-weight: bold;">✓ ¡NUEVAS TALLAS LISTAS PARA CANJEAR!</p>
            </div>
            
            <div style="padding: 24px;">
                <p style="font-size: 15px; margin-top: 0;"><strong>Paz y Bien.</strong></p>
                <p style="font-size: 14px; line-height: 1.5; color: #475569;">
                    Estimada familia de <strong>{student}</strong>: las prendas de sustitución correspondientes a su solicitud <strong>{ticket}</strong> ya han sido preparadas y están disponibles en portería.
                </p>

                <div style="background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 16px; margin: 18px 0;">
                    <div style="font-size: 11px; text-transform: uppercase; color: #047857; font-weight: bold;">Presente este código en ventanilla:</div>
                    <div style="font-size: 22px; font-weight: 900; color: #065f46; font-family: monospace; margin: 4px 0 8px 0;">{ticket}</div>
                    <div style="font-size: 13px; color: #064e3b;">
                        <strong>Punto de recogida:</strong> Portería del Colegio (c/ El Greco, 16)<br>
                        <strong>Horario:</strong> Lunes a Viernes de 08:00 a 18:30
                    </div>
                </div>

                <p style="font-size: 13px; color: #dc2626; font-weight: bold; line-height: 1.5;">
                    ⚠️ Es imprescindible entregar las prendas anteriores en portería con su etiqueta original intacta para poder retirar las nuevas.
                </p>
            </div>

            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px; text-align: center; font-size: 11px; color: #94a3b8;">
                Colegio San Buenaventura • Calle El Greco, 16 • Madrid • administracion@sanbuenaventura.org
            </div>
        </div>
    </body>
    </html>
    """

    return record_and_dispatch_email(order["id"], order["parent_email"], subject, body_text, body_html, "cambio_preparado")


def send_backorder_arrived_email(order, fulfilled_items, base_url="http://localhost:5050/"):
    """
    Notifica a la familia de que una o varias prendas que estaban AGOTADAS en su pedido ya han llegado a almacén.
    """
    locator = order["locator"]
    student = html.escape(str(order.get("student_name") or ""))
    parent = html.escape(str(order.get("parent_name") or ""))
    subject = f"¡Ya ha llegado tu prenda pendiente! [{locator}] - Colegio San Buenaventura"
    tracking_url = f"{base_url.rstrip('/')}/?locator={locator}"

    lines_txt = ""
    lines_html = ""
    extra_total = 0.0
    for it in fulfilled_items:
        qty = int(it.get("quantity") or 1)
        sub = float(it.get("subtotal") or 0.0)
        extra_total += sub
        p_name = str(it.get("product_name") or "")
        p_size = str(it.get("size") or "")
        lines_txt += f"- {qty}x {p_name} (Talla {p_size}): {sub:.2f} €\n"
        lines_html += f"<li style='margin-bottom:6px;'><strong>{qty}x {html.escape(p_name)}</strong> (Talla {html.escape(p_size)}) — <strong>{sub:.2f} €</strong></li>"

    body_text = f"""Paz y Bien.

Estimada familia de {order.get('student_name')} ({order.get('parent_name')}):

¡Buenas noticias! Ya hemos recibido reposición en el almacén del colegio de las siguientes prendas que tenía pendientes (reservadas como agotadas sin cargo previo) en su pedido {locator}:

{lines_txt}
Importe de estas prendas: {extra_total:.2f} €

Puede pasar a recogerlas por Portería del Colegio (C/ El Greco, 16) en horario de Lunes a Viernes de 08:00 a 18:30, indicando su localizador {locator}.

Consulte su pedido en: {tracking_url}

Atentamente,
Secretaría y Almacén de Uniformes
Colegio San Buenaventura
"""

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 20px; color: #334155;">
        <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 4px 6px rgba(0,0,0,0.05);">
            <div style="background: linear-gradient(135deg, #002B66 0%, #005CB9 100%); padding: 24px 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 20px; font-weight: 800;">COLEGIO SAN BUENAVENTURA</h1>
                <p style="color: #FEEBC8; margin: 6px 0 0 0; font-size: 13px; font-weight: bold;">📦 REPOSICIÓN DISPONIBLE • PRENDAS PENDIENTES</p>
            </div>
            <div style="padding: 24px;">
                <p style="font-size: 15px; margin-top: 0;"><strong>Paz y Bien.</strong></p>
                <p style="font-size: 14px; line-height: 1.5; color: #475569;">
                    Estimada familia de <strong>{student}</strong> ({parent}): ya tenemos disponibles en almacén las prendas que quedaron pendientes por falta de stock en su reserva <strong>{html.escape(locator)}</strong>:
                </p>
                <ul style="background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 14px 18px 14px 32px; font-size: 13px; color: #064e3b;">
                    {lines_html}
                </ul>
                <p style="font-size: 14px; font-weight: bold; color: #002B66;">
                    Importe pendiente de estas prendas: {extra_total:.2f} €
                </p>
                <div style="background: #f1f5f9; border-left: 4px solid #005CB9; padding: 14px 16px; margin: 18px 0; border-radius: 6px; font-size: 13px;">
                    <strong>Punto de recogida:</strong> Portería del Colegio (C/ El Greco, 16)<br>
                    <strong>Horario:</strong> Lunes a Viernes de 08:00 a 18:30<br>
                    <strong>Localizador:</strong> <span style="font-family:monospace; font-weight:bold;">{html.escape(locator)}</span>
                </div>
            </div>
            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px; text-align: center; font-size: 11px; color: #94a3b8;">
                Colegio San Buenaventura • Calle El Greco, 16 • Madrid • administracion@sanbuenaventura.org
            </div>
        </div>
    </body>
    </html>
    """

    return record_and_dispatch_email(order["id"], order["parent_email"], subject, body_text, body_html, "reposicion_disponible")


def send_family_change_request_email(order, items, family_message, base_url="http://localhost:5050/"):
    """
    Envía al correo del colegio (Secretaría / Uniformes) una solicitud de corrección o cambio
    redactada por la familia cuando ha cometido un error al hacer su reserva.
    La familia NO puede editar el pedido directamente; el personal lo ajusta en Administración/Portería/Lotes.
    """
    cfg = get_smtp_config()
    school_email = cfg.get("from_email") or "uniformes@sanbuenaventura.org"
    locator = order["locator"]
    student = html.escape(str(order.get("student_name") or ""))
    course = html.escape(str(order.get("student_course") or ""))
    parent = html.escape(str(order.get("parent_name") or ""))
    phone = html.escape(str(order.get("parent_phone") or ""))
    parent_email = html.escape(str(order.get("parent_email") or ""))
    safe_msg = html.escape(str(family_message or "")).replace("\n", "<br>")

    lines_txt = ""
    lines_html = ""
    for it in items:
        qty = int(it.get("quantity") or 1)
        p_name = str(it.get("product_name") or "")
        p_size = str(it.get("size") or "")
        lines_txt += f"- {qty}x {p_name} (Talla {p_size})\n"
        lines_html += f"<li><strong>{qty}x {html.escape(p_name)}</strong> (Talla {html.escape(p_size)})</li>"

    subject = f"Solicitud de corrección de pedido [{locator}] - {order.get('student_name', '')}"
    admin_url = f"{base_url.rstrip('/')}/admin"

    body_text = f"""SOLICITUD DE CORRECCIÓN DE RESERVA POR PARTE DE LA FAMILIA

Localizador: {locator}
Estado actual: {order.get('status')}
Alumno/a: {order.get('student_name')} ({order.get('student_course')})
Padre/Madre/Tutor: {order.get('parent_name')}
Teléfono: {order.get('parent_phone')}
Email familia: {order.get('parent_email')}

MENSAJE / CAMBIO SOLICITADO POR LA FAMILIA:
{family_message}

PRENDAS ACTUALES EN LA RESERVA:
{lines_txt}
Para revisar o editar este pedido accede al Panel de Gestión o Sector de Lotes:
{admin_url}
"""

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 20px; color: #334155;">
        <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0;">
            <div style="background: #002B66; padding: 20px; text-align: center; border-bottom: 4px solid #F5A623;">
                <h1 style="color: #ffffff; margin: 0; font-size: 18px; font-weight: 800;">SOLICITUD DE CORRECCIÓN DE RESERVA</h1>
                <p style="color: #FEEBC8; margin: 6px 0 0 0; font-size: 13px; font-weight: bold;">Localizador {html.escape(locator)}</p>
            </div>
            <div style="padding: 22px; font-size: 14px; line-height: 1.55;">
                <p style="margin-top:0;">Una familia ha enviado una solicitud de rectificación sobre su reserva (la familia no puede modificar el pedido por sí misma).</p>
                <div style="background: #fffbeb; border: 1px solid #fde68a; border-left: 4px solid #f59e0b; border-radius: 8px; padding: 14px; margin: 16px 0;">
                    <div style="font-size: 11px; text-transform: uppercase; color: #92400e; font-weight: bold; margin-bottom: 6px;">Mensaje de la familia:</div>
                    <div style="color: #1e293b; font-size: 14px;">{safe_msg}</div>
                </div>
                <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; font-size: 13px; margin-bottom: 14px;">
                    <strong>Alumno/a:</strong> {student} ({course})<br>
                    <strong>Tutor/a:</strong> {parent}<br>
                    <strong>Teléfono:</strong> {phone}<br>
                    <strong>Correo familia:</strong> <a href="mailto:{parent_email}">{parent_email}</a>
                </div>
                <div style="font-size: 13px;">
                    <strong>Prendas actuales en la reserva:</strong>
                    <ul style="margin-top:6px; padding-left:20px;">{lines_html}</ul>
                </div>
            </div>
            <div style="background: #f8fafc; border-top: 1px solid #e2e8f0; padding: 14px; text-align: center; font-size: 11px; color: #64748b;">
                Panel de Gestión de Uniformes • Colegio San Buenaventura
            </div>
        </div>
    </body>
    </html>
    """

    return record_and_dispatch_email(order["id"], school_email, subject, body_text, body_html, "solicitud_cambio_familia")
