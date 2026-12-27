function uniformApp() {
  const initialProducts = (window.__INITIAL_PRODUCTS__ && window.__INITIAL_PRODUCTS__.length > 0) ? window.__INITIAL_PRODUCTS__ : [];
  const initialCategories = (window.__INITIAL_CATEGORIES__ && window.__INITIAL_CATEGORIES__.length > 0) ? window.__INITIAL_CATEGORIES__ : [];
  
  const defaultSizes = {};
  initialProducts.forEach(p => {
    if (p.sizes && p.sizes.length > 0) {
      defaultSizes[p.id] = p.sizes[0];
    }
  });

  return {
    categories: initialCategories,
    products: initialProducts,
    selectedCategory: 'all',
    searchQuery: '',
    selectedSizes: defaultSizes,
    cart: [],
    loadingCatalog: false,

    // Modales y estados
    openCartDrawer: false,
    openCheckoutModal: false,
    openSuccessModal: false,
    openTrackerModal: false,
    openSizeGuideModal: false,
    openSizeGuide: false,
    openPrivacyModal: false,
    openReturnsPolicyModal: false,
    openExchangeModal: false,
    openPackModal: false,
    openRecommenderModal: false,
    lookbookMode: 'uniforme',
    lookbookModes: ['uniforme', 'infantil', 'chandal'],
    lookbookTimer: null,
    lookbookAutoRotate: true,
    activeHotspot: null,
    submittingOrder: false,
    errorMessage: '',
    toastMessage: '',
    confirmedOrder: null,
    copiedMessage: false,

    // Guía de Uniformidad por Etapa Escolar (Modo Compacto / Móvil)
    activeStage: 'infantil',
    showNoticeDetails: false,
    selectStage(stage) {
      this.activeStage = stage;
    },
    selectCategoryBySlug(slug, fallbackId) {
      const found = this.categories.find(c => c.slug === slug);
      this.selectedCategory = found ? found.id : fallbackId;
      this.searchQuery = '';
      this.scrollToCatalog();
    },
    filterByLookbookMode() {
      if (this.lookbookMode === 'infantil') {
        this.selectCategoryBySlug('uniforme-infantil', 1);
      } else if (this.lookbookMode === 'uniforme') {
        this.selectCategoryBySlug('uniforme-primaria-secundaria', 51);
      } else {
        this.selectCategoryBySlug('chandal-primaria-secundaria', 52);
      }
    },
    focusProductByQuery(query) {
      this.selectedCategory = 'all';
      this.searchQuery = query;
      this.scrollToCatalog();
    },
    focusProductByCode(code, fallbackQuery) {
      this.selectedCategory = 'all';
      const prod = this.products.find(p => (p.code || '').toUpperCase() === String(code || '').toUpperCase());
      this.searchQuery = prod ? prod.code : (fallbackQuery || code);
      this.scrollToCatalog();
    },
    closeAllModals() {
      this.openCartDrawer = false;
      this.openCheckoutModal = false;
      this.openSuccessModal = false;
      this.openTrackerModal = false;
      this.openSizeGuideModal = false;
      this.openSizeGuide = false;
      this.openPrivacyModal = false;
      this.openReturnsPolicyModal = false;
      this.openExchangeModal = false;
      this.openPackModal = false;
      this.openRecommenderModal = false;
      this.activeHotspot = null;
    },
    openCart() {
      this.toastMessage = '';
      this.openCartDrawer = true;
    },
    filterByStage(stage) {
      if (stage === 'infantil') {
        this.selectCategoryBySlug('uniforme-infantil', 1);
      } else if (stage === 'primaria' || stage === 'secundaria') {
        this.selectCategoryBySlug('uniforme-primaria-secundaria', 51);
      } else {
        this.selectedCategory = 'all';
        this.searchQuery = '';
        this.scrollToCatalog();
      }
    },

    // Packs Escolares
    activePack: null,
    packForm: {
      globalSize: 'T.8',
      studentName: '',
      itemSizes: {}
    },
    schoolPacks: [
      {
        id: 'infantil',
        name: 'Pack Educación Infantil (3 a 5 años)',
        badge: '🧸 Etapa Infantil',
        badgeColor: 'bg-emerald-100 text-emerald-800 border-emerald-300',
        description: 'Lote completo de Infantil: babi oficial, chándal completo infantil, 2 camisetas m/corta y pantalón corto.',
        sizes: ['T.2', 'T.3', 'T.4', 'T.5', 'T.6'],
        defaultSize: 'T.4',
        items: [
          { code: 'BAB-CSB', productName: 'Babi Escolar Oficial - CSB', qty: 1 },
          { code: 'CHA-INF', productName: 'Chándal Completo Infantil - CSB', qty: 1 },
          { code: 'CAM-MC-INF', productName: 'Camiseta de Manga Corta - INFANTIL', qty: 2 },
          { code: 'BER-INF', productName: 'Pantalón Corto de Deporte Infantil - CSB', qty: 1 }
        ]
      },
      {
        id: 'primaria_nina',
        name: 'Pack Primaria Niña Completo',
        badge: '👧 Primaria Niña',
        badgeColor: 'bg-pink-100 text-pink-800 border-pink-300',
        description: 'Falda oficial, jersey de punto, 2 polos m/corta y chándal completo con camiseta de deporte.',
        sizes: ['T.8', 'T.10', 'T.12', 'T.14'],
        defaultSize: 'T.8',
        items: [
          { code: 'FAL-CSB', productName: 'Falda uniforme - CSB', qty: 1 },
          { code: 'JER-CSB', productName: 'Jersey uniforme - CSB', qty: 1 },
          { code: 'POL-MC-CSB', productName: 'Polo M/corta - CSB', qty: 2 },
          { code: 'CHA-CSB', productName: 'Chándal Completo - CSB', qty: 1 },
          { code: 'CAM-DEP-CSB', productName: 'Camiseta de deporte - CSB', qty: 1 }
        ]
      },
      {
        id: 'primaria_nino',
        name: 'Pack Primaria Niño Completo',
        badge: '👦 Primaria Niño',
        badgeColor: 'bg-blue-100 text-blue-800 border-blue-300',
        description: 'Pantalón de vestir largo, jersey de punto, 2 polos m/corta y chándal completo con camiseta de deporte.',
        sizes: ['T.8', 'T.10', 'T.12', 'T.14'],
        defaultSize: 'T.8',
        items: [
          { code: 'PAN-LG-CSB', productName: 'Pantalón vestir largo - CSB', qty: 1 },
          { code: 'JER-CSB', productName: 'Jersey uniforme - CSB', qty: 1 },
          { code: 'POL-MC-CSB', productName: 'Polo M/corta - CSB', qty: 2 },
          { code: 'CHA-CSB', productName: 'Chándal Completo - CSB', qty: 1 },
          { code: 'CAM-DEP-CSB', productName: 'Camiseta de deporte - CSB', qty: 1 }
        ]
      },
      {
        id: 'deporte',
        name: 'Pack Deporte y E. Física',
        badge: '🏃 Equipación Deportiva',
        badgeColor: 'bg-amber-100 text-amber-800 border-amber-300',
        description: 'Equipación reglamentaria de Educación Física: chándal completo, 2 camisetas técnicas, bermuda y calcetines.',
        sizes: ['T.8', 'T.10', 'T.12', 'T.14', 'T.16', 'T.18'],
        defaultSize: 'T.10',
        items: [
          { code: 'CHA-CSB', productName: 'Chándal Completo - CSB', qty: 1 },
          { code: 'BER-DEP-CSB', productName: 'Pantalón corto de deporte - CSB', qty: 1 },
          { code: 'CAM-DEP-CSB', productName: 'Camiseta de deporte - CSB', qty: 2 },
          { code: 'CAL-CT-CSB', productName: 'Calcetín corto azul marino - CSB', qty: 2 }
        ]
      }
    ],

    // Recomendador de Talla Inteligente
    recommenderHeight: 125,
    recommenderAge: 7,
    recommenderGarmentType: 'superior',

    // Solicitud de corrección por correo (la familia no puede editar el pedido directamente)
    showChangeRequestBox: false,
    changeRequestEmail: '',
    changeRequestMessage: '',
    submittingChangeRequest: false,
    changeRequestError: '',
    changeRequestSuccess: '',

    // Formulario de reserva (datos fiscales opcionales y plegados por defecto)
    showOptionalBilling: false,
    billingNameTouched: false,
    orderForm: {
      student_name: '',
      student_course: '',
      parent_name: '',
      parent_phone: '',
      parent_email: '',
      parent_nif: '',
      billing_name: '',
      billing_address: '',
      billing_postal_code: '',
      billing_city: '',
      payment_method: 'Recibo en Plataforma Institucional del Colegio',
      notes: '',
      rgpd_accepted: false
    },

    // Tracker
    trackerInput: '',
    trackedOrder: null,
    trackerError: '',
    trackingLoading: false,

    init() {
      this.loadCartFromStorage();
      const initialLoc = window.__INITIAL_LOCATOR__ || '';
      this.initApp(initialLoc);
    },

    loadCartFromStorage() {
      try {
        const saved = localStorage.getItem('csb_uniformes_cart_v1');
        if (saved) {
          const parsed = JSON.parse(saved);
          if (Array.isArray(parsed)) {
            this.cart = parsed.map((it, idx) => ({
              ...it,
              _uid: it._uid || ('ci-' + Date.now() + '-' + idx + '-' + Math.random().toString(36).slice(2, 7))
            }));
          }
        }
      } catch (e) {}
    },

    saveCartToStorage() {
      try {
        localStorage.setItem('csb_uniformes_cart_v1', JSON.stringify(this.cart));
      } catch (e) {}
    },

    initApp(initialLocator) {
      // Inicializar tallas por defecto si hiciera falta
      this.products.forEach(p => {
        if (p.sizes && p.sizes.length > 0 && !this.selectedSizes[p.id]) {
          this.selectedSizes[p.id] = p.sizes[0];
        }
      });
      if (this.products.length === 0) {
        this.fetchCatalog();
      }
      const urlParams = new URLSearchParams(window.location.search);
      const loc = initialLocator || urlParams.get('locator');
      if (loc) {
        this.trackerInput = loc;
        this.openTrackerModal = true;
        this.trackOrder();
      }
      if (urlParams.get('pack')) {
        const pk = this.schoolPacks.find(p => p.id === urlParams.get('pack'));
        if (pk) this.openConfigurePackModal(pk);
      }
      if (urlParams.get('recommender') === '1') {
        this.openRecommenderModal = true;
      }
      let look = urlParams.get('look');
      if (look === 'primaria') look = 'uniforme';
      if (look === 'patio') look = 'chandal';
      if (look && ['uniforme', 'infantil', 'chandal'].includes(look)) {
        this.lookbookMode = look;
      }
      this.startLookbookRotation();
    },

    startLookbookRotation() {
      if (this.lookbookTimer) clearInterval(this.lookbookTimer);
      this.lookbookTimer = setInterval(() => {
        if (!this.lookbookAutoRotate || this.openCartDrawer || this.openCheckoutModal || this.openPackModal || this.openTrackerModal || this.openRecommenderModal) return;
        const currentIdx = this.lookbookModes.indexOf(this.lookbookMode);
        const nextIdx = (currentIdx + 1) % this.lookbookModes.length;
        this.lookbookMode = this.lookbookModes[nextIdx];
        this.activeHotspot = null;
      }, 5000);
    },

    setLookbook(mode) {
      this.lookbookMode = mode;
      this.activeHotspot = null;
      this.startLookbookRotation();
    },

    nextLookbook() {
      const currentIdx = this.lookbookModes.indexOf(this.lookbookMode);
      const nextIdx = (currentIdx + 1) % this.lookbookModes.length;
      this.lookbookMode = this.lookbookModes[nextIdx];
      this.activeHotspot = null;
      this.startLookbookRotation();
    },

    async fetchCatalog() {
      try {
        const res = await fetch('/api/catalog');
        const data = await res.json();
        if (data.categories) this.categories = data.categories;
        if (data.products) this.products = data.products;

        // Inicializar tallas por defecto para cada producto
        this.products.forEach(p => {
          if (p.sizes && p.sizes.length > 0 && !this.selectedSizes[p.id]) {
            this.selectedSizes[p.id] = p.sizes[0];
          }
        });
      } catch (e) {
        console.error("Error cargando catálogo", e);
      } finally {
        this.loadingCatalog = false;
      }
    },

    getProductById(id) {
      return this.products.find(p => p.id === id) || null;
    },

    isProductVisible(productId) {
      const p = this.products.find(x => x.id === productId);
      if (!p) return true;
      const matchCategory = this.selectedCategory === 'all' || p.category_id === this.selectedCategory;
      const matchSearch = !this.searchQuery || 
        p.name.toLowerCase().includes(this.searchQuery.toLowerCase()) || 
        (p.description && p.description.toLowerCase().includes(this.searchQuery.toLowerCase())) ||
        (p.code && p.code.toLowerCase().includes(this.searchQuery.toLowerCase()));
      return matchCategory && matchSearch;
    },

    scrollToCatalog() {
      const el = document.getElementById('catalogo');
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    },

    get visibleProductsCount() {
      return this.products.filter(p => this.isProductVisible(p.id)).length;
    },

    get filteredProducts() {
      return this.products.filter(p => {
        const matchCategory = this.selectedCategory === 'all' || p.category_id === this.selectedCategory;
        const matchSearch = !this.searchQuery || 
          p.name.toLowerCase().includes(this.searchQuery.toLowerCase()) || 
          p.description.toLowerCase().includes(this.searchQuery.toLowerCase());
        return matchCategory && matchSearch;
      });
    },

    isSizeOutOfStock(product, size) {
      if (!product) return false;
      if (product.is_out_of_stock) return true;
      const s = size || this.selectedSizes[product.id] || (product.sizes ? product.sizes[0] : null);
      if (!s) return false;
      const oos = product.out_of_stock_sizes || [];
      return oos.includes(s);
    },

    isProductOutOfStock(product) {
      if (!product) return false;
      if (product.is_out_of_stock) return true;
      const oos = product.out_of_stock_sizes || [];
      const allSizes = product.sizes || [];
      return allSizes.length > 0 && allSizes.every(s => oos.includes(s));
    },

    isCurrentSizeOutOfStock(product) {
      if (!product) return false;
      const size = this.selectedSizes[product.id] || (product.sizes ? product.sizes[0] : null);
      return this.isSizeOutOfStock(product, size);
    },

    getOfficialPriceForSize(product, size) {
      if (!product) return 0;
      const s = size || this.selectedSizes[product.id] || (product.sizes ? product.sizes[0] : null);
      if (s && product.size_prices && product.size_prices[s] !== undefined) {
        return product.size_prices[s];
      }
      return product.price;
    },

    getCurrentPrice(product) {
      if (!product) return 0;
      const size = this.selectedSizes[product.id] || (product.sizes ? product.sizes[0] : null);
      if (this.isSizeOutOfStock(product, size)) {
        return 0; // Agotado: 0,00 € (No se cobra ahora)
      }
      return this.getPriceForSize(product, size);
    },

    getPriceForSize(product, size) {
      if (!product) return 0;
      if (size && product.size_prices && product.size_prices[size] !== undefined) {
        return product.size_prices[size];
      }
      return product.price;
    },

    hasVariableSizePrices(product) {
      if (!product || !product.size_prices) return false;
      const vals = Object.values(product.size_prices).map(Number);
      if (vals.length < 2) return false;
      return new Set(vals).size > 1;
    },

    addToCart(product, customSize, studentName, customQty) {
      if (!product) return;
      const size = customSize || this.selectedSizes[product.id] || (product.sizes ? product.sizes[0] : 'Única');
      const isOos = this.isSizeOutOfStock(product, size);
      const officialPrice = this.getOfficialPriceForSize(product, size);
      // REGLA: Si está agotado NO se cobra (0 €), se queda pendiente para dar el resto al llegar
      const unitPrice = isOos ? 0 : officialPrice;
      const student = (studentName || '').trim();
      const qtyToAdd = parseInt(customQty || 1, 10);

      const existing = this.cart.find(it => it.product_id === product.id && it.size === size && (it.student_name || '') === student);
      if (existing) {
        existing.quantity += qtyToAdd;
        existing.is_out_of_stock = isOos;
        existing.official_price = officialPrice;
        existing.unit_price = unitPrice;
      } else {
        this.cart.push({
          _uid: 'ci-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8),
          product_id: product.id,
          product_name: product.name,
          size: size,
          unit_price: unitPrice,
          official_price: officialPrice,
          is_out_of_stock: isOos,
          quantity: qtyToAdd,
          image_url: product.image_url,
          student_name: student
        });
      }

      if (isOos) {
        this.showToast(`📋 Prenda AGOTADA reservada: ${qtyToAdd}x ${product.name} (${size}) - 0,00 € (Pendiente de cobro al llegar reposición)`);
      } else {
        this.showToast(`Añadido: ${qtyToAdd}x ${product.name} (${size})` + (student ? ` [${student}]` : '') + ` - ${this.formatMoney(unitPrice * qtyToAdd)}`);
      }
      this.saveCartToStorage();
    },

    get upsellSuggestions() {
      const inCartIds = new Set(this.cart.map(it => it.product_id));
      const inCartProds = this.cart.map(it => this.getProductById(it.product_id)).filter(Boolean);
      const inCartCodes = new Set(inCartProds.map(p => p.code || ''));
      const onlyInfantil = inCartProds.length > 0 && inCartProds.every(p => p.category_id === 1 || (p.code || '').endsWith('-INF') || p.code === 'BAB-CSB');

      const excludedCodes = new Set();
      if (inCartCodes.has('CHA-CSB')) {
        excludedCodes.add('SUD-CSB');
        excludedCodes.add('PAN-DEP-CSB');
      }
      if (inCartCodes.has('CHA-INF')) {
        excludedCodes.add('SUD-INF');
        excludedCodes.add('PAN-INF');
      }

      const priorityCodes = onlyInfantil
        ? ['CAL-BL-INF', 'CAM-MC-INF', 'BAB-CSB', 'BER-INF', 'CHA-INF']
        : ['POL-MC-CSB', 'JER-CSB', 'CAM-DEP-CSB', 'CAL-LG-CSB', 'CAL-CT-CSB', 'BER-DEP-CSB', 'CHA-CSB'];

      const candidates = this.products.filter(p => !inCartIds.has(p.id) && !excludedCodes.has(p.code || '') && priorityCodes.includes(p.code || ''));
      candidates.sort((a, b) => priorityCodes.indexOf(a.code || '') - priorityCodes.indexOf(b.code || ''));
      return candidates.slice(0, 2);
    },

    get hasMultipleSiblingsInCart() {
      const names = new Set(this.cart.map(it => (it.student_name || '').trim()).filter(Boolean));
      return names.size > 1;
    },

    updateCartQuantity(index, newQty) {
      if (newQty <= 0) {
        this.cart.splice(index, 1);
      } else {
        this.cart[index].quantity = newQty;
      }
      this.saveCartToStorage();
    },

    removeCartItem(index) {
      this.cart.splice(index, 1);
      this.saveCartToStorage();
    },

    clearCart() {
      if (this.cart.length === 0) return;
      if (!confirm('¿Vaciar todas las prendas de tu reserva actual?')) return;
      this.cart = [];
      this.saveCartToStorage();
      this.showToast('Reserva vaciada.');
    },

    get totalCartCount() {
      return this.cart.reduce((sum, item) => sum + item.quantity, 0);
    },

    get cartTotal() {
      return this.cart.reduce((sum, item) => sum + (item.unit_price * item.quantity), 0);
    },

    get cartHasOutOfStockItems() {
      return this.cart.some(it => it.is_out_of_stock);
    },

    get outOfStockItemsCount() {
      return this.cart.filter(it => it.is_out_of_stock).reduce((sum, it) => sum + it.quantity, 0);
    },

    showToast(msg) {
      this.toastMessage = msg;
      setTimeout(() => { this.toastMessage = ''; }, 3000);
    },

    async submitOrder() {
      this.submittingOrder = true;
      this.errorMessage = '';

      try {
        if (!this.orderForm.billing_name) {
          this.orderForm.billing_name = this.orderForm.parent_name;
        }
        const payload = {
          ...this.orderForm,
          items: this.cart
        };

        const res = await fetch('/api/orders', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });

        const result = await res.json();
        if (!res.ok) {
          throw new Error(result.error || 'Error al tramitar la reserva');
        }

        this.confirmedOrder = result;
        this.cart = [];
        this.saveCartToStorage();
        this.openCheckoutModal = false;
        this.openSuccessModal = true;

        // Limpiar formulario excepto datos de familia para comodidad
        this.orderForm.student_name = '';
        this.orderForm.student_course = '';
        this.orderForm.notes = '';

      } catch (err) {
        this.errorMessage = err.message;
      } finally {
        this.submittingOrder = false;
      }
    },

    copyLocator(loc) {
      if (!loc) return;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(loc).catch(() => {});
      } else {
        const ta = document.createElement('textarea');
        ta.value = loc;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand('copy'); } catch (e) {}
        document.body.removeChild(ta);
      }
      this.copiedMessage = true;
      setTimeout(() => { this.copiedMessage = false; }, 2500);
    },

    async trackOrder() {
      if (!this.trackerInput) return;
      this.trackingLoading = true;
      this.trackerError = '';
      this.trackedOrder = null;

      try {
        const res = await fetch(`/api/orders/${encodeURIComponent(this.trackerInput.trim().toUpperCase())}`);
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || 'Reserva no encontrada');
        }
        this.trackedOrder = data;
        this.showChangeRequestBox = false;
        this.changeRequestEmail = '';
        this.changeRequestMessage = '';
        this.changeRequestError = '';
        this.changeRequestSuccess = '';
      } catch (err) {
        this.trackerError = err.message;
      } finally {
        this.trackingLoading = false;
      }
    },

    async submitChangeRequest() {
      if (!this.trackedOrder || !this.trackedOrder.order) return;
      this.changeRequestError = '';
      this.changeRequestSuccess = '';
      if (!this.changeRequestMessage || this.changeRequestMessage.trim().length < 5) {
        this.changeRequestError = 'Por favor, indica claramente qué prenda, talla o dato necesitas corregir.';
        return;
      }
      this.submittingChangeRequest = true;
      try {
        const res = await fetch(`/api/orders/${encodeURIComponent(this.trackedOrder.order.locator)}/request-change`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            sender_email: (this.changeRequestEmail || '').trim(),
            message: this.changeRequestMessage.trim()
          })
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || 'No se pudo enviar tu solicitud.');
        }
        this.changeRequestSuccess = data.message;
        this.changeRequestMessage = '';
        this.showToast('✉️ Solicitud de corrección enviada al colegio');
        await this.trackOrder();
      } catch (e) {
        this.changeRequestError = e.message;
      } finally {
        this.submittingChangeRequest = false;
      }
    },

    isStepActive(stepNum, currentStatus) {
      const orderSteps = {
        'Pdte en preparación': 2,
        'Pendiente': 1,
        'En preparación': 2,
        'Preparado con prendas agotadas': 3,
        'Preparado completo': 3,
        'Listo para recoger': 3,
        'Entregado parcial (pdte agotado)': 4,
        'Entregado': 4,
        'En trámite cambio/devolución': 4
      };
      const currentLevel = orderSteps[currentStatus] || 1;
      return currentLevel >= stepNum;
    },

    getCategoryName(catId) {
      const c = this.categories.find(cat => cat.id === catId);
      return c ? c.name : 'Uniformidad';
    },

    getShortCategoryName(catId) {
      const c = this.categories.find(cat => cat.id === catId);
      if (!c) return 'Uniforme';
      if (c.slug === 'uniforme-infantil') return 'Infantil';
      if (c.slug === 'chandal-primaria-secundaria') return 'Deporte / Chándal';
      if (c.slug === 'uniforme-primaria-secundaria') return 'Uniforme';
      return c.name;
    },

    getCategoryProductCount(catId) {
      if (catId === 'all') return this.products.length;
      return this.products.filter(p => p.category_id === catId).length;
    },

    formatMoney(val) {
      return Number(val || 0).toLocaleString('es-ES', { style: 'currency', currency: 'EUR' });
    },

    getProductSizes(productName) {
      const prod = this.products.find(p => p.name.trim().toLowerCase() === (productName || '').trim().toLowerCase());
      if (prod && prod.sizes && prod.sizes.length > 0) {
        return prod.sizes;
      }
      return ['T.2', 'T.3', 'T.4', 'T.5', 'T.6', 'T.8', 'T.10', 'T.12', 'T.14', 'T.16', 'T.18', 'T.20'];
    },

    // ================= METODOS PACKS POR ETAPA ESCOLAR =================
    findProductForPackItem(it) {
      if (!it) return null;
      if (it.code) {
        const byCode = this.products.find(p => (p.code || '').toUpperCase() === it.code.toUpperCase());
        if (byCode) return byCode;
      }
      return this.findProductByName(it.productName);
    },

    getPackItemKey(it) {
      return it.code || it.productName;
    },

    calculatePackTotal(pack) {
      if (!pack || !pack.items) return 0;
      let total = 0;
      const refSize = pack.defaultSize || 'T.8';
      for (const it of pack.items) {
        const prod = this.findProductForPackItem(it);
        if (prod) {
          const sz = (prod.sizes && prod.sizes.includes(refSize)) ? refSize : (prod.sizes ? prod.sizes[0] : refSize);
          if (!this.isSizeOutOfStock(prod, sz)) {
            total += this.getPriceForSize(prod, sz) * (it.qty || 1);
          }
        }
      }
      return total;
    },

    calculateActivePackTotal() {
      if (!this.activePack || !this.activePack.items) return 0;
      let total = 0;
      for (const it of this.activePack.items) {
        const prod = this.findProductForPackItem(it);
        const key = this.getPackItemKey(it);
        if (prod) {
          const sz = this.packForm.itemSizes[key] || this.packForm.globalSize || (prod.sizes ? prod.sizes[0] : 'T.8');
          if (!this.isSizeOutOfStock(prod, sz)) {
            total += this.getPriceForSize(prod, sz) * (it.qty || 1);
          }
        }
      }
      return total;
    },

    getPackItemSizes(it, pack) {
      const prod = typeof it === 'object' ? this.findProductForPackItem(it) : this.findProductByName(it);
      if (prod && prod.sizes && prod.sizes.length > 0) {
        return prod.sizes;
      }
      return (pack && pack.sizes) ? pack.sizes : ['T.6', 'T.8', 'T.10', 'T.12'];
    },

    onGlobalSizeChange(newSize) {
      this.packForm.globalSize = newSize;
      if (this.activePack && this.activePack.items) {
        this.activePack.items.forEach(it => {
          const key = this.getPackItemKey(it);
          const sizes = this.getPackItemSizes(it, this.activePack);
          this.packForm.itemSizes[key] = sizes.includes(newSize) ? newSize : sizes[0];
        });
      }
    },

    findProductByName(name) {
      if (!name) return null;
      const clean = name.toLowerCase().replace(/[^a-z0-9]/g, '');
      return this.products.find(p => {
        const pClean = p.name.toLowerCase().replace(/[^a-z0-9]/g, '');
        return pClean.includes(clean) || clean.includes(pClean);
      }) || null;
    },

    openConfigurePackModal(pack) {
      this.activePack = pack;
      const def = pack.defaultSize || 'T.8';
      this.packForm.globalSize = def;
      this.packForm.studentName = '';
      this.packForm.itemSizes = {};
      pack.items.forEach(it => {
        const key = this.getPackItemKey(it);
        const sizes = this.getPackItemSizes(it, pack);
        this.packForm.itemSizes[key] = sizes.includes(def) ? def : sizes[0];
      });
      this.openPackModal = true;
    },

    openPackById(packId) {
      const pack = this.schoolPacks.find(p => p.id === packId);
      if (pack) {
        this.openConfigurePackModal(pack);
      }
    },

    addPackToCart() {
      if (!this.activePack) return;
      let addedCount = 0;
      const student = (this.packForm.studentName || '').trim();

      for (const it of this.activePack.items) {
        const prod = this.findProductForPackItem(it);
        const key = this.getPackItemKey(it);
        if (prod) {
          const itemSize = this.packForm.itemSizes[key] || this.packForm.globalSize || prod.sizes[0];
          const qty = it.qty || 1;
          this.addToCart(prod, itemSize, student, qty);
          addedCount += qty;
        }
      }

      this.openPackModal = false;
      this.toastMessage = '';
      this.openCartDrawer = true;
    },

    // ================= METODOS RECOMENDADOR INTELIGENTE DE TALLA =================
    get sizeRecommendation() {
      const h = Number(this.recommenderHeight) || 120;
      const age = Number(this.recommenderAge) || 7;
      const gType = this.recommenderGarmentType || 'superior';

      let size = 'T.8';
      let heightRange = '117 - 128 cm';
      let nextSize = 'T.10';
      let nextRange = '129 - 140 cm';

      if (h < 95) {
        size = 'T.2'; heightRange = '86 - 94 cm'; nextSize = 'T.3'; nextRange = '95 - 100 cm';
      } else if (h <= 104) {
        size = 'T.4'; heightRange = '99 - 104 cm'; nextSize = 'T.6'; nextRange = '105 - 116 cm';
      } else if (h <= 116) {
        size = 'T.6'; heightRange = '105 - 116 cm'; nextSize = 'T.8'; nextRange = '117 - 128 cm';
      } else if (h <= 128) {
        size = 'T.8'; heightRange = '117 - 128 cm'; nextSize = 'T.10'; nextRange = '129 - 140 cm';
      } else if (h <= 140) {
        size = 'T.10'; heightRange = '129 - 140 cm'; nextSize = 'T.12'; nextRange = '141 - 152 cm';
      } else if (h <= 152) {
        size = 'T.12'; heightRange = '141 - 152 cm'; nextSize = 'T.14'; nextRange = '153 - 162 cm';
      } else if (h <= 162) {
        size = 'T.14'; heightRange = '153 - 162 cm'; nextSize = 'T.16'; nextRange = '163 - 170 cm';
      } else if (h <= 170) {
        size = 'T.16'; heightRange = '163 - 170 cm'; nextSize = 'T.18'; nextRange = '171 - 176 cm';
      } else {
        size = 'T.18'; heightRange = '171 - 176 cm'; nextSize = 'T.20'; nextRange = '> 176 cm';
      }

      // Cálculo de margen de crecimiento
      const maxH = parseInt(heightRange.split('-')[1]) || h;
      const diff = maxH - h;
      let advice = '';

      if (diff <= 4) {
        advice = `El alumno/a está en el tramo superior de la ${size}. Para que el uniforme le dure holgado durante todo el curso escolar, recomendamos valorar la ${nextSize} (${nextRange}).`;
      } else if (gType === 'babi' || gType === 'deporte') {
        advice = `Para prendas de abrigo como el babi o la chaqueta de chándal, una talla más (${nextSize}) permite llevar jerséis debajo en invierno con total libertad de movimiento.`;
      } else {
        advice = `La talla ${size} se ajusta perfectamente a la estatura actual de ${h} cm para el curso escolar según el patronaje oficial del Colegio San Buenaventura.`;
      }

      return {
        recommendedSize: size,
        heightRange: heightRange,
        nextSize: nextSize,
        advice: advice
      };
    },

    applyRecommendedSizeToAll() {
      const rec = this.sizeRecommendation.recommendedSize;
      this.products.forEach(p => {
        if (p.sizes && p.sizes.includes(rec)) {
          this.selectedSizes[p.id] = rec;
        }
      });
      this.openRecommenderModal = false;
      this.showToast(`Talla ${rec} seleccionada para las prendas del catálogo.`);
    }

  };
}

// Exponer globalmente tanto en window como en Alpine.data
window.uniformApp = uniformApp;
document.addEventListener('alpine:init', () => {
  if (window.Alpine) {
    window.Alpine.data('uniformApp', uniformApp);
  }
});
