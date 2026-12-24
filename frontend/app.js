(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const state = {
    customers: [],
    products: [],
    orders: [],
    addresses: [],
    customerId: "",
    currentView: "store",
    orderFilter: "all",
    cart: new Map(),
    productQuantities: new Map(),
    lastSuggestedAddress: "",
    chatBusy: false,
    chatSessionId: "",
    orderBusy: false,
    isSeller: false,
    sellerKey: "",
    sellerPreviousCustomer: "",
    sellerSection: "overview",
    sellerOverview: null,
    sellerProducts: [],
    sellerOrders: [],
    sellerTickets: [],
    activeProductId: "",
    toastTimer: null,
  };

  const ui = {
    customerSelect: byId("customerSelect"),
    productGrid: byId("productGrid"),
    productCount: byId("productCount"),
    catalogMessage: byId("catalogMessage"),
    productSearch: byId("productSearch"),
    inStockOnly: byId("inStockOnly"),
    sortProducts: byId("sortProducts"),
    cartBadge: byId("cartBadge"),
    cartItemCount: byId("cartItemCount"),
    cartItems: byId("cartItems"),
    cartSubtotal: byId("cartSubtotal"),
    cartTotal: byId("cartTotal"),
    shippingAddress: byId("shippingAddress"),
    addressSuggestion: byId("addressSuggestion"),
    orderNote: byId("orderNote"),
    checkoutForm: byId("checkoutForm"),
    placeOrderButton: byId("placeOrderButton"),
    orderSuccess: byId("orderSuccess"),
    successOrderCode: byId("successOrderCode"),
    ordersList: byId("ordersList"),
    ordersAccount: byId("ordersAccount"),
    chatToggle: byId("chatToggle"),
    chatDrawer: byId("chatDrawer"),
    chatMessages: byId("chatMessages"),
    chatForm: byId("chatForm"),
    chatInput: byId("chatInput"),
    sendChatButton: byId("sendChatButton"),
    toast: byId("toast"),
    sellerNav: byId("sellerNav"),
    sellerLoginBackdrop: byId("sellerLoginBackdrop"),
    sellerLoginForm: byId("sellerLoginForm"),
    sellerPinInput: byId("sellerPinInput"),
    sellerLoginError: byId("sellerLoginError"),
    sellerLoginSubmit: byId("sellerLoginSubmit"),
    sellerStats: byId("sellerStats"),
    sellerProductsList: byId("sellerProductsList"),
    sellerOrdersList: byId("sellerOrdersList"),
    sellerTicketsList: byId("sellerTicketsList"),
    productCommentForm: byId("productCommentForm"),
    productCommentsList: byId("productCommentsList"),
    productCommentText: byId("commentText"),
    productCommentRating: byId("commentRating"),
    submitProductComment: byId("submitProductComment"),
    chatActiveProduct: byId("chatActiveProduct"),
    chatActiveProductName: byId("chatActiveProductName"),
    clearActiveProduct: byId("clearActiveProduct"),
    askAboutActiveProduct: byId("askAboutActiveProduct"),
    chatSuggestions: document.querySelector(".chat-suggestions"),
  };

  const SELLER_OPTION = "SELLER01";

  const artStyles = [
    { test: /sữa|vinamilk|milk/i, icon: "🥛", background: "#edf4ea", label: "Tươi ngon mỗi ngày" },
    { test: /rau|cải|thực phẩm tươi/i, icon: "🥬", background: "#eaf3e3", label: "Từ vườn nhà" },
    { test: /đồ uống|nước|trà|cà phê/i, icon: "🍊", background: "#fbf0dc", label: "Vị ngon tự nhiên" },
    { test: /gia dụng|nồi|bình|điện/i, icon: "🍳", background: "#f4ede3", label: "Tiện ích gia đình" },
    { test: /gia vị|nước mắm|muối|đường/i, icon: "🧂", background: "#f7eedf", label: "Đậm đà bữa cơm" },
    { test: /bánh|mì|ngũ cốc/i, icon: "🍞", background: "#f7eee3", label: "Thơm ngon mỗi sáng" },
  ];

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[character]);
  }

  function money(value) {
    const amount = Number(value);
    if (!Number.isFinite(amount)) return "—";
    return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 }).format(amount)} ₫`;
  }

  function currentCustomer() {
    return state.customers.find((customer) => customer.customer_id === state.customerId) || null;
  }

  function artFor(product) {
    const searchText = `${product.name || ""} ${product.category || ""}`;
    return artStyles.find((style) => style.test.test(searchText))
      || { icon: "🛍️", background: "#f0f3e8", label: "Lựa chọn cho gia đình" };
  }

  function setActiveProduct(product) {
    state.activeProductId = product ? String(product.product_id) : "";
    if (!ui.chatActiveProduct) return;
    if (!product) {
      ui.chatActiveProduct.hidden = true;
      ui.chatActiveProductName.textContent = "";
      ui.chatSuggestions.innerHTML = `
        <button type="button" data-question="Kiểm tra đơn hàng của tôi">Kiểm tra đơn hàng của tôi <span>→</span></button>
        <button type="button" data-question="Tôi đã đặt những sản phẩm gì?">Tôi đã đặt những sản phẩm gì? <span>→</span></button>
        <button type="button" data-question="Chính sách đổi trả thế nào?">Chính sách đổi trả thế nào? <span>→</span></button>
        <button type="button" data-question="Tôi cần hỗ trợ về đơn hàng">Tôi cần hỗ trợ về đơn hàng <span>→</span></button>`;
      return;
    }
    ui.chatActiveProductName.textContent = product.name;
    ui.chatActiveProduct.hidden = false;
    ui.chatSuggestions.innerHTML = `
      <button type="button" data-question="Khách hàng đánh giá sản phẩm này thế nào?">Khách đánh giá sản phẩm này thế nào? <span>→</span></button>
      <button type="button" data-question="Sản phẩm này có đặc điểm và cách bảo quản thế nào?">Đặc điểm và cách bảo quản <span>→</span></button>
      <button type="button" data-question="Giá và tồn kho của sản phẩm này?">Giá và tồn kho <span>→</span></button>
      <button type="button" data-question="Sản phẩm này đổi trả trong điều kiện nào?">Điều kiện đổi trả <span>→</span></button>`;
  }

  async function request(url, options = {}) {
    let response;
    try {
      response = await fetch(url, {
        cache: "no-store",
        ...options,
        headers: {
          ...(options.body ? { "Content-Type": "application/json" } : {}),
          ...(options.headers || {}),
        },
      });
    } catch {
      throw new Error("Chưa thể kết nối cửa hàng. Vui lòng thử lại sau.");
    }

    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
    if (!response.ok) {
      const detail = data && typeof data === "object" ? data.detail : "";
      const error = new Error(detail || "Thao tác chưa hoàn tất. Vui lòng thử lại.");
      error.status = response.status;
      throw error;
    }
    return data;
  }

  async function sellerRequest(url, options = {}) {
    if (!state.sellerKey) throw new Error("Vui lòng đăng nhập người bán.");
    try {
      return await request(url, {
        ...options,
        headers: {
          ...(options.headers || {}),
          Authorization: `Bearer ${state.sellerKey}`,
        },
      });
    } catch (error) {
      if (error.status === 401 && state.isSeller) {
        leaveSellerMode();
        showToast("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
      }
      throw error;
    }
  }

  function showToast(message) {
    ui.toast.textContent = message;
    ui.toast.classList.add("show");
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => ui.toast.classList.remove("show"), 3200);
  }

  function navigate(view, { updateHash = true } = {}) {
    const productHash = String(view).startsWith("product/");
    const requestedView = productHash ? "product" : view;
    const allowedViews = state.isSeller
      ? ["seller"]
      : ["store", "cart", "account", "product"];
    const nextView = allowedViews.includes(requestedView)
      ? requestedView
      : (state.isSeller ? "seller" : "store");
    state.currentView = nextView;
    if (nextView !== "product") setActiveProduct(null);
    document.querySelectorAll(".page-view").forEach((section) => {
      const active = section.dataset.page === nextView;
      section.hidden = !active;
      section.classList.toggle("active", active);
    });
    document.querySelectorAll(".nav-link[data-view]").forEach((button) => {
      const active = button.dataset.view === nextView;
      button.classList.toggle("active", active);
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
    document.querySelectorAll(".customer-nav-link").forEach((button) => {
      button.hidden = state.isSeller;
    });
    ui.sellerNav.hidden = !state.isSeller;
    ui.chatToggle.hidden = state.isSeller;
    if (state.isSeller) {
      ui.chatDrawer.hidden = true;
      ui.chatToggle.setAttribute("aria-expanded", "false");
    }
    const hashTarget = productHash ? view : nextView;
    if (updateHash && window.location.hash !== `#${hashTarget}`) {
      window.history.pushState({ view: hashTarget }, "", `#${hashTarget}`);
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
    if (nextView === "account") loadOrders().catch((error) => showToast(error.message));
    if (nextView === "cart") renderCart();
    if (nextView === "seller") loadSellerData().catch((error) => showToast(error.message));
  }

  function handleHashNavigation() {
    const hash = window.location.hash.slice(1);
    if (hash.startsWith("product/")) {
      const productId = decodeURIComponent(hash.slice("product/".length));
      navigate(`product/${productId}`, { updateHash: false });
      openProductDetails(productId).catch((error) =>
        showToast(error.message),
      );
      return;
    }
    const allowedViews = state.isSeller
      ? ["seller"]
      : ["store", "cart", "account"];
    navigate(allowedViews.includes(hash) ? hash : "store", {
      updateHash: false,
    });
  }

  async function loadCustomers(preferredId = state.customerId) {
    const result = await request("/api/customers");
    state.customers = Array.isArray(result) ? result : [];
    if (!state.customers.length) throw new Error("Hiện chưa có tài khoản khách hàng.");
    state.customerId = state.customers.some((customer) => customer.customer_id === preferredId)
      ? preferredId
      : state.customers[0].customer_id;
    ui.customerSelect.innerHTML = state.customers.map((customer) => `
      <option value="${escapeHtml(customer.customer_id)}">
        ${escapeHtml(customer.full_name)} · ${escapeHtml(customer.customer_id)}
      </option>`).join("") + `
      <option value="${SELLER_OPTION}">Người bán · Quản lý cửa hàng</option>`;
    ui.customerSelect.value = state.isSeller ? SELLER_OPTION : state.customerId;
    renderMember();
  }

  async function loadProducts() {
    const result = await request("/api/products");
    state.products = Array.isArray(result) ? result : [];
    const validIds = new Set(state.products.map((product) => String(product.product_id)));
    [...state.cart.keys()].forEach((id) => {
      if (!validIds.has(id)) state.cart.delete(id);
    });
    [...state.productQuantities.keys()].forEach((id) => {
      if (!validIds.has(id)) state.productQuantities.delete(id);
    });
    renderProducts();
    renderCart();
  }

  async function loadProductComments(productId) {
    const comments = await request(
      `/api/products/${encodeURIComponent(productId)}/comments`,
    );
    if (state.activeProductId !== productId) return;
    const product = state.products.find(
      (item) => String(item.product_id) === productId,
    );
    const count = Number(product?.comment_count) || comments.length;
    const average = Number(product?.average_rating);
    byId("productReviewSummary").textContent = count
      ? `${average > 0 ? `${average.toFixed(1)} sao · ` : ""}${count} nhận xét`
      : "Chưa có nhận xét";
    ui.productCommentsList.innerHTML = comments.length
      ? comments.map((comment) => {
        const rating = Math.min(5, Math.max(1, Number(comment.rating) || 0));
        return `
          <article class="product-comment">
            <div class="product-comment-header">
              <span>${escapeHtml(comment.full_name)}</span>
              <span class="product-comment-rating" aria-label="${rating} trên 5 sao">
                ${"★".repeat(rating)}${"☆".repeat(5 - rating)}
              </span>
            </div>
            <p>${escapeHtml(comment.comment_text)}</p>
            <time>${escapeHtml(dateLabel(comment.created_at))}</time>
          </article>`;
      }).join("")
      : '<p class="product-comments-empty">Sản phẩm chưa có nhận xét. Hãy là người đầu tiên chia sẻ nhé.</p>';
  }

  async function openProductDetails(productId) {
    const product = state.products.find(
      (item) => String(item.product_id) === productId,
    );
    if (!product) return;
    setActiveProduct(product);
    navigate(`product/${productId}`, { updateHash: true });
    byId("productViewName").textContent = product.name;
    byId("productViewCategory").textContent =
      product.category || "Bách hóa";
    byId("productViewMeta").textContent =
      `${money(product.price)} · Còn ${Number(product.stock) || 0} ${product.unit || "món"}`;
    byId("productViewDescription").textContent = product.description
      || "Cửa hàng chưa cập nhật mô tả chi tiết cho sản phẩm này.";
    const image = byId("productViewImage");
    if (product.image_url) {
      image.src = product.image_url;
      image.alt = product.name;
      byId("productViewImageWrap").hidden = false;
      image.onerror = () => {
        byId("productViewImageWrap").hidden = true;
      };
    } else {
      image.removeAttribute("src");
      byId("productViewImageWrap").hidden = true;
    }
    ui.productCommentsList.innerHTML =
      '<p class="product-comments-empty">Đang tải nhận xét…</p>';
    try {
      await loadProductComments(productId);
    } catch (error) {
      ui.productCommentsList.innerHTML =
        `<p class="product-comments-empty">${escapeHtml(error.message)}</p>`;
    }
  }

  function closeProductDetails() {
    navigate("store");
  }

  async function submitProductComment(event) {
    event.preventDefault();
    const productId = state.activeProductId;
    const commentText = ui.productCommentText.value.trim();
    if (!productId || !commentText) {
      showToast("Vui lòng nhập nội dung nhận xét.");
      return;
    }
    ui.submitProductComment.disabled = true;
    try {
      await request(
        `/api/products/${encodeURIComponent(productId)}/comments`,
        {
          method: "POST",
          body: JSON.stringify({
            customer_id: state.customerId,
            rating: Number(ui.productCommentRating.value),
            comment_text: commentText,
          }),
        },
      );
      ui.productCommentText.value = "";
      await loadProducts();
      await loadProductComments(productId);
      showToast("Cảm ơn bạn đã chia sẻ nhận xét.");
    } catch (error) {
      showToast(error.message);
    } finally {
      ui.submitProductComment.disabled = false;
    }
  }

  async function loadOrders() {
    if (!state.customerId) return;
    const result = await request(
      `/api/orders?customer_id=${encodeURIComponent(state.customerId)}`,
    );
    state.orders = Array.isArray(result) ? result : [];
    renderOrders();
  }

  async function loadAddresses() {
    if (!state.customerId) return;
    const result = await request(
      `/api/customers/${encodeURIComponent(state.customerId)}/addresses`,
    );
    state.addresses = Array.isArray(result) ? result : [];
    const preferred = state.addresses.find((address) => Number(address.is_default) === 1)
      || state.addresses[0]
      || null;
    const suggested = preferred?.full_address || "";
    ui.addressSuggestion.textContent = suggested
      ? `Địa chỉ đã lưu: ${suggested}`
      : "Bạn có thể nhập địa chỉ nhận hàng bên dưới.";
    if (!ui.shippingAddress.value.trim() || ui.shippingAddress.value === state.lastSuggestedAddress) {
      ui.shippingAddress.value = suggested;
    }
    state.lastSuggestedAddress = suggested;
    renderMember();
  }

  function renderMember() {
    const customer = currentCustomer();
    const name = customer?.full_name || "Thành viên FreshMart";
    const tier = customer?.membership_tier || "Thành viên";
    const address = state.addresses.find((item) => Number(item.is_default) === 1)
      || state.addresses[0]
      || null;
    byId("recipientName").textContent = name;
    byId("recipientMembership").textContent = `${tier} · Mã thành viên ${customer?.customer_id || ""}`;
    byId("memberName").textContent = name;
    byId("memberTier").textContent = tier;
    byId("memberCode").textContent = `MÃ THÀNH VIÊN  ·  ${customer?.customer_id || ""}`;
    byId("memberPhone").textContent = "Số điện thoại: Chưa cập nhật";
    byId("memberAddress").textContent = address?.full_address
      ? `Địa chỉ: ${address.full_address}`
      : "Địa chỉ: Chưa có địa chỉ lưu";
    ui.ordersAccount.textContent = customer ? `${customer.customer_id} · ${customer.full_name}` : "";
  }

  function visibleProducts() {
    const keyword = ui.productSearch.value.trim().toLocaleLowerCase("vi");
    let products = state.products.filter((product) => {
      const searchable = `${product.name || ""} ${product.category || ""} ${product.sku || ""}`
        .toLocaleLowerCase("vi");
      return (!keyword || searchable.includes(keyword))
        && (!ui.inStockOnly.checked || Number(product.stock) > 0);
    });
    if (ui.sortProducts.value === "price-asc") {
      products = products.slice().sort((first, second) => Number(first.price) - Number(second.price));
    } else if (ui.sortProducts.value === "price-desc") {
      products = products.slice().sort((first, second) => Number(second.price) - Number(first.price));
    }
    return products;
  }

  function renderProducts() {
    const products = visibleProducts();
    ui.productCount.textContent = `${products.length} sản phẩm`;
    ui.catalogMessage.hidden = products.length > 0;
    ui.catalogMessage.textContent = state.products.length
      ? "Chưa tìm thấy sản phẩm phù hợp. Hãy thử từ khóa khác nhé."
      : "Sản phẩm đang được chuẩn bị. Vui lòng quay lại sau.";
    ui.productGrid.innerHTML = products.map((product) => {
      const id = String(product.product_id);
      const art = artFor(product);
      const stock = Math.max(0, Number(product.stock) || 0);
      const quantity = Math.min(
        Math.max(1, Number(state.productQuantities.get(id)) || 1),
        Math.max(1, stock),
      );
      const soldOut = stock <= 0;
      const productImage = product.image_url
        ? `<img class="product-photo" src="${escapeHtml(product.image_url)}" alt="${escapeHtml(product.name)}" loading="lazy" onerror="this.hidden=true">`
        : "";
      return `
        <article class="product-card" data-product-card="${escapeHtml(id)}">
          <div class="product-art" style="--art-bg:${art.background}">
            ${productImage}
            <span class="product-art-icon" aria-hidden="true">${art.icon}</span>
            <span class="product-art-label">${escapeHtml(art.label)}</span>
          </div>
          <div class="product-info">
            <div class="product-meta">
              <span class="product-category">${escapeHtml(product.category || "Bách hóa")}</span>
              <span class="stock-label ${soldOut ? "out" : ""}">
                ${soldOut ? "Tạm hết hàng" : `Còn ${stock} ${escapeHtml(product.unit || "món")}`}
              </span>
            </div>
            <h3 class="product-name">${escapeHtml(product.name)}</h3>
            <div class="product-unit">Quy cách: ${escapeHtml(product.unit || "Đơn vị")}</div>
            <p class="product-description-preview">
              ${escapeHtml(product.description || "Mô tả chi tiết đang được cập nhật.")}
            </p>
            <div class="product-rating-summary">
              ${Number(product.comment_count) > 0
                ? `★ ${Number(product.average_rating || 0).toFixed(1)} · ${Number(product.comment_count)} nhận xét`
                : "Chưa có nhận xét"}
            </div>
            <button class="product-detail-button" type="button"
              data-product-details="${escapeHtml(id)}">Chi tiết &amp; đánh giá →</button>
            <div class="product-price">${money(product.price)} <small>/ ${escapeHtml(product.unit || "món")}</small></div>
            <div class="product-actions">
              <div class="quantity-stepper" aria-label="Chọn số lượng">
                <button type="button" data-quantity-action="decrease" data-product-id="${escapeHtml(id)}"
                  aria-label="Giảm số lượng" ${soldOut || quantity <= 1 ? "disabled" : ""}>−</button>
                <span>${quantity}</span>
                <button type="button" data-quantity-action="increase" data-product-id="${escapeHtml(id)}"
                  aria-label="Tăng số lượng" ${soldOut || quantity >= stock ? "disabled" : ""}>+</button>
              </div>
              <button class="add-button" type="button" data-add-product="${escapeHtml(id)}"
                ${soldOut ? "disabled" : ""}>
                ${soldOut ? "Hết hàng" : '<span aria-hidden="true">＋</span> Thêm vào giỏ hàng'}
              </button>
            </div>
          </div>
        </article>`;
    }).join("");
  }

  function cartEntries() {
    return [...state.cart.entries()].map(([id, quantity]) => ({
      product: state.products.find((product) => String(product.product_id) === id),
      quantity,
    })).filter((entry) => entry.product);
  }

  function cartTotals() {
    const subtotal = cartEntries().reduce(
      (total, entry) => total + Number(entry.product.price || 0) * entry.quantity,
      0,
    );
    return { subtotal, shipping: 0, total: subtotal };
  }

  function renderCart() {
    const entries = cartEntries();
    const itemCount = entries.reduce((sum, entry) => sum + entry.quantity, 0);
    const totals = cartTotals();
    ui.cartBadge.textContent = String(itemCount);
    ui.cartItemCount.textContent = `${itemCount} ${itemCount === 1 ? "món" : "món"}`;
    ui.cartSubtotal.textContent = money(totals.subtotal);
    ui.cartTotal.textContent = money(totals.total);
    ui.placeOrderButton.disabled = state.orderBusy || entries.length === 0;

    if (!entries.length) {
      ui.cartItems.innerHTML = `
        <div class="checkout-empty">
          <div>
            <span class="checkout-empty-icon" aria-hidden="true">🧺</span>
            <strong>Giỏ hàng đang chờ món ngon</strong>
            <p>Ghé cửa hàng và chọn những sản phẩm bạn yêu thích nhé.</p>
            <button type="button" class="button button-primary" data-view="store">Đến cửa hàng</button>
          </div>
        </div>`;
      return;
    }

    ui.cartItems.innerHTML = entries.map(({ product, quantity }) => {
      const id = String(product.product_id);
      const art = artFor(product);
      const lineTotal = Number(product.price || 0) * quantity;
      const stock = Number(product.stock) || 0;
      return `
        <article class="checkout-line">
          <div class="checkout-line-art" style="--art-bg:${art.background}" aria-hidden="true">${art.icon}</div>
          <div class="checkout-line-info">
            <strong>${escapeHtml(product.name)}</strong>
            <small>${money(product.price)} / ${escapeHtml(product.unit || "món")}</small>
            <div class="checkout-line-bottom">
              <div class="quantity-stepper" aria-label="Số lượng trong giỏ">
                <button type="button" data-cart-action="decrease" data-cart-id="${escapeHtml(id)}"
                  aria-label="Giảm số lượng">−</button>
                <span>${quantity}</span>
                <button type="button" data-cart-action="increase" data-cart-id="${escapeHtml(id)}"
                  aria-label="Tăng số lượng" ${quantity >= stock ? "disabled" : ""}>+</button>
              </div>
              <button class="remove-item" type="button" data-cart-action="remove"
                data-cart-id="${escapeHtml(id)}">Xóa món</button>
            </div>
          </div>
          <div class="checkout-line-price">${money(lineTotal)}</div>
        </article>`;
    }).join("");
  }

  function statusClass(status) {
    const normalized = String(status || "").toLocaleLowerCase("vi");
    if (normalized.includes("đã giao")) return "delivered";
    if (normalized.includes("hủy")) return "cancelled";
    return "";
  }

  function displayPayment(method) {
    const labels = {
      COD: "Thanh toán khi nhận hàng",
      BANK_TRANSFER: "Chuyển khoản ngân hàng",
      E_WALLET: "Ví điện tử",
    };
    return labels[method] || method || "Chưa cập nhật";
  }

  function dateLabel(value) {
    if (!value) return "";
    const date = new Date(String(value).replace(" ", "T"));
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("vi-VN");
  }

  function filteredOrders() {
    if (state.orderFilter === "all") return state.orders;
    return state.orders.filter((order) => order.status === state.orderFilter);
  }

  function renderOrders() {
    renderMember();
    const orders = filteredOrders();
    if (!orders.length) {
      ui.ordersList.innerHTML = `
        <div class="order-empty">
          ${state.orders.length
            ? "Chưa có đơn hàng ở trạng thái này."
            : "Bạn chưa có đơn hàng nào. Hãy ghé cửa hàng để chọn món yêu thích nhé."}
        </div>`;
      return;
    }
    ui.ordersList.innerHTML = orders.map((order) => {
      const status = order.status || "Đang xử lý";
      const items = (order.items || []).map((item) => {
        const quantity = Number(item.quantity) || 0;
        const unitPrice = Number(item.unit_price) || 0;
        const total = item.line_total ?? unitPrice * quantity;
        return `
          <div class="order-item">
            <span>${escapeHtml(item.name)} · ${quantity} ${escapeHtml(item.unit || "món")} × ${money(unitPrice)}</span>
            <span>${money(total)}</span>
          </div>`;
      }).join("");
      return `
        <article class="order-card">
          <div class="order-card-header">
            <div>
              <p class="order-code">Đơn hàng ${escapeHtml(order.order_code)}</p>
              <span class="order-date">${escapeHtml(dateLabel(order.created_at))}</span>
            </div>
            <span class="order-status ${statusClass(status)}">${escapeHtml(status)}</span>
          </div>
          <div class="order-details">
            <div class="order-detail">
              <span>Đơn vị vận chuyển</span>
              <strong>${escapeHtml(order.carrier || "Đang chuẩn bị")}</strong>
            </div>
            <div class="order-detail">
              <span>Mã vận đơn</span>
              <strong>${escapeHtml(order.tracking_code || "Sẽ cập nhật sau")}</strong>
            </div>
            <div class="order-detail">
              <span>Hành trình</span>
              <strong>${escapeHtml(order.tracking_status || "Đang chuẩn bị đơn hàng")}</strong>
            </div>
            <div class="order-detail">
              <span>Thanh toán</span>
              <strong>${escapeHtml(displayPayment(order.payment_method))} · ${escapeHtml(order.payment_status || "Chưa cập nhật")}</strong>
            </div>
            <div class="order-detail">
              <span>Địa chỉ nhận hàng</span>
              <strong>${escapeHtml(order.shipping_address || "Chưa có địa chỉ")}</strong>
            </div>
          </div>
          <div class="order-items">${items || '<span class="result-count">Chưa có chi tiết sản phẩm.</span>'}</div>
          <div class="order-total"><span>Tổng đơn hàng</span><strong>${money(order.total_amount)}</strong></div>
        </article>`;
    }).join("");
  }

  async function loadSellerData() {
    const [overview, products, orders, tickets] = await Promise.all([
      sellerRequest("/api/seller/overview"),
      sellerRequest("/api/seller/products"),
      sellerRequest("/api/seller/orders"),
      sellerRequest("/api/seller/tickets"),
    ]);
    state.sellerOverview = overview;
    state.sellerProducts = products;
    state.sellerOrders = orders;
    state.sellerTickets = tickets;
    byId("sellerWelcome").textContent = SELLER_OPTION;
    renderSellerOverview();
    renderSellerProducts();
    renderSellerOrders();
    renderSellerTickets();
  }

  function renderSellerOverview() {
    const overview = state.sellerOverview;
    if (!overview) return;
    const stats = [
      ["Sản phẩm", overview.product_count],
      ["Sắp hết hàng", overview.low_stock_count],
      ["Tổng đơn hàng", overview.order_count],
      ["Chờ xử lý", overview.pending_order_count],
      ["Đang giao", overview.shipping_order_count],
    ];
    ui.sellerStats.innerHTML = stats.map(([label, value]) => `
      <article class="seller-stat">
        <span>${escapeHtml(label)}</span>
        <strong>${Number(value) || 0}</strong>
      </article>`).join("");
    const lowStock = overview.low_stock_products || [];
    byId("lowStockList").innerHTML = lowStock.length
      ? lowStock.map((product) => `
        <div class="seller-compact-row">
          <div>
            <strong>${escapeHtml(product.name)}</strong>
            <small>${escapeHtml(product.product_id)}</small>
          </div>
          <span class="seller-compact-value">${Number(product.stock)} ${escapeHtml(product.unit || "món")}</span>
        </div>`).join("")
      : '<p class="seller-empty">Không có sản phẩm nào sắp hết hàng.</p>';
    const needingAttention = state.sellerOrders
      .filter((order) => ["Đang xử lý", "Đang giao hàng"].includes(order.status))
      .slice(0, 5);
    byId("sellerRecentOrders").innerHTML = needingAttention.length
      ? needingAttention.map((order) => `
        <div class="seller-compact-row">
          <div>
            <strong>${escapeHtml(order.order_code)} · ${escapeHtml(order.customer_name)}</strong>
            <small>${escapeHtml(order.status)}</small>
          </div>
          <span class="seller-compact-value">${money(order.total_amount)}</span>
        </div>`).join("")
      : '<p class="seller-empty">Hiện không có đơn cần chuẩn bị.</p>';
  }

  function renderSellerProducts() {
    byId("sellerProductCount").textContent = `${state.sellerProducts.length} sản phẩm`;
    ui.sellerProductsList.innerHTML = state.sellerProducts.length
      ? state.sellerProducts.map((product) => `
        <article class="seller-product-card">
          <div class="seller-product-title">
            <div>
              <strong>${escapeHtml(product.name)}</strong>
              <small>${escapeHtml(product.product_id)} · ${escapeHtml(product.sku)}</small>
            </div>
            <span class="seller-compact-value">${money(product.price)}</span>
          </div>
          <form class="seller-product-form" data-product-id="${escapeHtml(product.product_id)}">
            <div class="seller-product-edit-grid">
              <label class="seller-field">
                <span>Tên sản phẩm</span>
                <input name="name" required maxlength="200" value="${escapeHtml(product.name)}">
              </label>
              <label class="seller-field">
                <span>Danh mục</span>
                <input name="category" required maxlength="100" value="${escapeHtml(product.category)}">
              </label>
              <label class="seller-field">
                <span>Đơn vị</span>
                <input name="unit" required maxlength="40" value="${escapeHtml(product.unit)}">
              </label>
              <label class="seller-field">
                <span>Giá bán (đ)</span>
                <input name="price" type="number" min="0" step="1" required value="${Number(product.price)}">
              </label>
              <label class="seller-field">
                <span>Tồn kho</span>
                <input name="stock" type="number" min="0" step="1" required value="${Number(product.stock)}">
              </label>
              <label class="seller-field seller-field-wide">
                <span>Mô tả</span>
                <textarea name="description" rows="2" maxlength="2000">${escapeHtml(product.description || "")}</textarea>
              </label>
              <label class="seller-field seller-field-wide">
                <span>URL ảnh sản phẩm</span>
                <input name="image_url" type="url" maxlength="2000"
                  value="${escapeHtml(product.image_url || "")}" placeholder="https://.../san-pham.jpg">
              </label>
            </div>
            <button class="button button-outline" type="submit">Lưu thay đổi</button>
          </form>
        </article>`).join("")
      : '<p class="seller-empty">Chưa có sản phẩm.</p>';
  }

  function renderSellerOrders() {
    byId("sellerOrdersCount").textContent = `${state.sellerOrders.length} đơn hàng`;
    const statusOptions = [
      "Đang xử lý",
      "Đang giao hàng",
      "Đã giao hàng",
      "Đã hủy",
    ];
    ui.sellerOrdersList.innerHTML = state.sellerOrders.length
      ? state.sellerOrders.map((order) => `
        <article class="seller-order-card">
          <div class="seller-order-title">
            <div>
              <strong>${escapeHtml(order.order_code)} · ${escapeHtml(order.customer_name)} (${escapeHtml(order.customer_id)})</strong>
              <small>${escapeHtml(dateLabel(order.created_at))} · ${money(order.total_amount)}</small>
            </div>
            <span class="order-status ${statusClass(order.status)}">${escapeHtml(order.status)}</span>
          </div>
          <div class="seller-order-items">
            ${(order.items || []).map((item) => `
              <span>${escapeHtml(item.name)} × ${Number(item.quantity)}</span>`).join("")}
          </div>
          <form class="seller-order-form" data-order-code="${escapeHtml(order.order_code)}">
            <label class="seller-field">
              <span>Trạng thái</span>
              <select name="status">
                ${statusOptions.map((status) => `
                  <option value="${escapeHtml(status)}" ${order.status === status ? "selected" : ""}>
                    ${escapeHtml(status)}
                  </option>`).join("")}
              </select>
            </label>
            <label class="seller-field">
              <span>Đơn vị vận chuyển</span>
              <input name="carrier" maxlength="80" value="${escapeHtml(order.carrier || "")}">
            </label>
            <label class="seller-field">
              <span>Mã vận đơn</span>
              <input name="tracking_code" maxlength="100" value="${escapeHtml(order.tracking_code || "")}">
            </label>
            <label class="seller-field">
              <span>Cập nhật hành trình</span>
              <input name="tracking_status" maxlength="200" value="${escapeHtml(order.tracking_status || "")}">
            </label>
            <button class="button button-outline" type="submit">Cập nhật đơn hàng</button>
          </form>
        </article>`).join("")
      : '<p class="seller-empty">Chưa có đơn hàng.</p>';
  }

  function ticketStatusLabel(status) {
    const labels = {
      OPEN: "Mới tiếp nhận",
      IN_PROGRESS: "Đang xử lý",
      RESOLVED: "Đã xử lý",
      CLOSED: "Đã đóng",
    };
    return labels[status] || status;
  }

  function renderSellerTickets() {
    byId("sellerTicketsCount").textContent = `${state.sellerTickets.length} phiếu`;
    const statuses = ["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"];
    ui.sellerTicketsList.innerHTML = state.sellerTickets.length
      ? state.sellerTickets.map((ticket) => `
        <article class="seller-ticket-card">
          <div class="seller-ticket-title">
            <div>
              <strong>${escapeHtml(ticket.ticket_id)} · ${escapeHtml(ticket.customer_name)} (${escapeHtml(ticket.customer_id)})</strong>
              <small>${escapeHtml(ticket.order_code || "Không gắn đơn hàng")} · ${escapeHtml(ticket.category)}</small>
            </div>
            <span class="order-status">${escapeHtml(ticketStatusLabel(ticket.status))}</span>
          </div>
          <p class="seller-ticket-copy">${escapeHtml(ticket.description)}</p>
          <form class="seller-ticket-form" data-ticket-id="${escapeHtml(ticket.ticket_id)}">
            <label class="seller-field">
              <span>Trạng thái phiếu</span>
              <select name="status">
                ${statuses.map((status) => `
                  <option value="${status}" ${ticket.status === status ? "selected" : ""}>
                    ${ticketStatusLabel(status)}
                  </option>`).join("")}
              </select>
            </label>
            <label class="seller-field">
              <span>Ghi chú xử lý</span>
              <textarea name="resolution_note" rows="2" maxlength="2000"
                placeholder="Ghi lại kết quả hỗ trợ">${escapeHtml(ticket.resolution_note || "")}</textarea>
            </label>
            <button class="button button-outline" type="submit">Lưu xử lý</button>
          </form>
        </article>`).join("")
      : '<p class="seller-empty">Chưa có phiếu hỗ trợ cần xử lý.</p>';
  }

  function setSellerSection(name) {
    const allowed = ["overview", "products", "orders", "tickets"];
    state.sellerSection = allowed.includes(name) ? name : "overview";
    document.querySelectorAll("[data-seller-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.sellerPanel !== state.sellerSection;
    });
    document.querySelectorAll("[data-seller-tab]").forEach((button) => {
      button.classList.toggle("active", button.dataset.sellerTab === state.sellerSection);
    });
  }

  function openSellerLogin() {
    ui.sellerLoginError.hidden = true;
    ui.sellerLoginError.textContent = "";
    ui.sellerLoginBackdrop.hidden = false;
    ui.sellerPinInput.value = "";
    window.setTimeout(() => ui.sellerPinInput.focus(), 0);
  }

  function closeSellerLogin() {
    ui.sellerLoginBackdrop.hidden = true;
    ui.sellerPinInput.value = "";
    ui.customerSelect.value = state.isSeller ? SELLER_OPTION : state.customerId;
  }

  function enterSellerMode(key) {
    state.sellerKey = key;
    state.isSeller = true;
    ui.sellerLoginBackdrop.hidden = true;
    ui.customerSelect.value = SELLER_OPTION;
    setSellerSection("overview");
    navigate("seller");
  }

  function leaveSellerMode() {
    state.sellerKey = "";
    state.isSeller = false;
    ui.sellerLoginBackdrop.hidden = true;
    ui.customerSelect.value = state.customerId;
    navigate("store");
    loadOrders().catch((error) => showToast(error.message));
  }

  async function loginSeller(event) {
    event.preventDefault();
    if (ui.sellerLoginSubmit.disabled) return;
    ui.sellerLoginSubmit.disabled = true;
    ui.sellerLoginError.hidden = true;
    try {
      const result = await request("/api/seller/login", {
        method: "POST",
        body: JSON.stringify({
          seller_id: SELLER_OPTION,
          pin: ui.sellerPinInput.value,
        }),
      });
      enterSellerMode(result.access_key);
      showToast("Đã đăng nhập khu vực quản lý cửa hàng.");
    } catch (error) {
      ui.sellerLoginError.textContent = error.message;
      ui.sellerLoginError.hidden = false;
      ui.sellerPinInput.select();
    } finally {
      ui.sellerLoginSubmit.disabled = false;
    }
  }

  async function createSellerProduct(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const payload = {
      name: String(formData.get("name") || "").trim(),
      category: String(formData.get("category") || "").trim(),
      unit: String(formData.get("unit") || "").trim(),
      price: Number(formData.get("price")),
      stock: Number(formData.get("stock")),
      description: String(formData.get("description") || "").trim() || null,
      image_url: String(formData.get("image_url") || "").trim() || null,
    };
    try {
      const product = await sellerRequest("/api/seller/products", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      form.reset();
      await Promise.all([loadSellerData(), loadProducts()]);
      showToast(`Đã thêm ${product.name} vào cửa hàng.`);
    } catch (error) {
      showToast(error.message);
    }
  }

  async function updateSellerProduct(event) {
    event.preventDefault();
    const form = event.target.closest(".seller-product-form");
    if (!form) return;
    const formData = new FormData(form);
    const payload = {
      name: String(formData.get("name") || "").trim(),
      category: String(formData.get("category") || "").trim(),
      unit: String(formData.get("unit") || "").trim(),
      price: Number(formData.get("price")),
      stock: Number(formData.get("stock")),
      description: String(formData.get("description") || "").trim(),
      image_url: String(formData.get("image_url") || "").trim() || null,
    };
    try {
      await sellerRequest(
        `/api/seller/products/${encodeURIComponent(form.dataset.productId)}`,
        { method: "PATCH", body: JSON.stringify(payload) },
      );
      await Promise.all([loadSellerData(), loadProducts()]);
      showToast("Thông tin sản phẩm đã được cập nhật.");
    } catch (error) {
      showToast(error.message);
    }
  }

  async function updateSellerOrder(event) {
    event.preventDefault();
    const form = event.target.closest(".seller-order-form");
    if (!form) return;
    const formData = new FormData(form);
    const payload = {
      status: String(formData.get("status") || ""),
      carrier: String(formData.get("carrier") || "").trim() || null,
      tracking_code: String(formData.get("tracking_code") || "").trim() || null,
      tracking_status: String(formData.get("tracking_status") || "").trim() || null,
    };
    try {
      await sellerRequest(
        `/api/seller/orders/${encodeURIComponent(form.dataset.orderCode)}/status`,
        { method: "PATCH", body: JSON.stringify(payload) },
      );
      await Promise.all([loadSellerData(), loadOrders()]);
      showToast(`Đã cập nhật đơn ${form.dataset.orderCode}.`);
    } catch (error) {
      showToast(error.message);
    }
  }

  async function updateSellerTicket(event) {
    event.preventDefault();
    const form = event.target.closest(".seller-ticket-form");
    if (!form) return;
    const formData = new FormData(form);
    try {
      await sellerRequest(
        `/api/seller/tickets/${encodeURIComponent(form.dataset.ticketId)}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            status: String(formData.get("status") || ""),
            resolution_note: String(formData.get("resolution_note") || "").trim(),
          }),
        },
      );
      await loadSellerData();
      showToast(`Phiếu ${form.dataset.ticketId} đã được cập nhật.`);
    } catch (error) {
      showToast(error.message);
    }
  }

  async function refreshStore({ quiet = false } = {}) {
    try {
      if (state.isSeller) {
        await Promise.all([loadSellerData(), loadProducts()]);
        if (!quiet) showToast("Thông tin cửa hàng đã được cập nhật.");
        return;
      }
      await Promise.all([loadProducts(), loadOrders(), loadAddresses()]);
      if (!quiet) showToast("Cửa hàng và đơn hàng đã được cập nhật.");
    } catch (error) {
      showToast(error.message);
    }
  }

  async function changeCustomer(customerId) {
    if (customerId === SELLER_OPTION) {
      state.sellerPreviousCustomer = state.customerId;
      ui.customerSelect.value = SELLER_OPTION;
      openSellerLogin();
      return;
    }
    const leavingSeller = state.isSeller;
    if (leavingSeller) {
      state.sellerKey = "";
      state.isSeller = false;
    }
    if (customerId === state.customerId) {
      if (leavingSeller) navigate("store");
      return;
    }
    state.customerId = customerId;
    state.addresses = [];
    state.orders = [];
    state.lastSuggestedAddress = "";
    state.chatSessionId = "";
    ui.chatMessages.replaceChildren();
    ui.shippingAddress.value = "";
    state.cart.clear();
    state.productQuantities.clear();
    renderCart();
    renderProducts();
    if (leavingSeller) navigate("store");
    try {
      await Promise.all([loadOrders(), loadAddresses()]);
      showToast("Đã chuyển tài khoản và cập nhật thông tin mua sắm.");
    } catch (error) {
      showToast(error.message);
    }
  }

  function setProductQuantity(productId, delta) {
    const product = state.products.find((item) => String(item.product_id) === productId);
    if (!product) return;
    const stock = Number(product.stock) || 0;
    const next = Math.min(stock, Math.max(1, (state.productQuantities.get(productId) || 1) + delta));
    state.productQuantities.set(productId, next);
    renderProducts();
  }

  function addProduct(productId) {
    const product = state.products.find((item) => String(item.product_id) === productId);
    if (!product) return;
    const stock = Number(product.stock) || 0;
    const currentQuantity = state.cart.get(productId) || 0;
    const chosenQuantity = state.productQuantities.get(productId) || 1;
    if (currentQuantity + chosenQuantity > stock) {
      showToast(`Chỉ còn ${stock} ${product.unit || "món"} trong cửa hàng.`);
      return;
    }
    state.cart.set(productId, currentQuantity + chosenQuantity);
    renderCart();
    showToast(`${product.name} đã được thêm vào giỏ hàng.`);
  }

  function updateCart(productId, action) {
    const quantity = state.cart.get(productId) || 0;
    if (action === "remove" || (action === "decrease" && quantity <= 1)) {
      state.cart.delete(productId);
    } else if (action === "decrease") {
      state.cart.set(productId, quantity - 1);
    } else if (action === "increase") {
      const product = state.products.find((item) => String(item.product_id) === productId);
      if (product && quantity < Number(product.stock)) state.cart.set(productId, quantity + 1);
      else showToast("Số lượng đã đạt mức hàng còn lại.");
    }
    renderCart();
  }

  async function placeOrder(event) {
    event.preventDefault();
    if (state.orderBusy) return;
    if (!state.cart.size) {
      showToast("Giỏ hàng của bạn đang trống.");
      return;
    }
    if (!ui.shippingAddress.value.trim()) {
      ui.shippingAddress.focus();
      showToast("Vui lòng nhập địa chỉ nhận hàng.");
      return;
    }

    state.orderBusy = true;
    ui.placeOrderButton.disabled = true;
    ui.placeOrderButton.textContent = "Đang gửi đơn hàng…";
    try {
      const paymentMethod = document.querySelector('input[name="paymentMethod"]:checked')?.value || "COD";
      const created = await request("/api/orders", {
        method: "POST",
        body: JSON.stringify({
          customer_id: state.customerId,
          items: cartEntries().map(({ product, quantity }) => ({
            product_id: product.product_id,
            quantity,
          })),
          shipping_address: ui.shippingAddress.value.trim(),
          payment_method: paymentMethod,
          note: byId("orderNote").value.trim() || null,
        }),
      });
      state.cart.clear();
      state.productQuantities.clear();
      byId("orderNote").value = "";
      ui.successOrderCode.textContent = created.order_code || "";
      ui.orderSuccess.hidden = false;
      await Promise.all([loadProducts(), loadOrders()]);
      renderCart();
      showToast(`Đơn hàng ${created.order_code} đã được tiếp nhận.`);
    } catch (error) {
      showToast(error.message);
    } finally {
      state.orderBusy = false;
      ui.placeOrderButton.textContent = "Đặt hàng ngay →";
      renderCart();
    }
  }

  function addChatMessage(text, kind, ticketId) {
    const article = document.createElement("article");
    article.className = `chat-message ${kind}`;
    const author = document.createElement("span");
    author.className = "message-author";
    author.textContent = kind === "customer" ? "Bạn" : "CSKH";
    const message = document.createElement("p");
    message.textContent = text;
    article.append(author, message);
    if (ticketId) {
      const ticket = document.createElement("span");
      ticket.className = "chat-ticket";
      ticket.textContent = `Mã phiếu hỗ trợ: ${ticketId}`;
      article.append(ticket);
    }
    ui.chatMessages.append(article);
    ui.chatMessages.scrollTop = ui.chatMessages.scrollHeight;
    return article;
  }

  function newSessionId() {
    if (window.crypto?.randomUUID) return `fresh_${window.crypto.randomUUID()}`;
    return `fresh_${Date.now()}_${Math.random().toString(36).slice(2)}`;
  }

  async function sendChat(event, suggestedText) {
    if (event) event.preventDefault();
    const message = (suggestedText || ui.chatInput.value).trim();
    if (!message || state.chatBusy) return;
    ui.chatInput.value = "";
    addChatMessage(message, "customer");
    state.chatBusy = true;
    ui.sendChatButton.disabled = true;
    const activeCustomerId = state.customerId;
    if (!state.chatSessionId) state.chatSessionId = newSessionId();
    const activeSessionId = state.chatSessionId;
    const pending = addChatMessage("FreshMart đang chuẩn bị câu trả lời cho bạn…", "staff");
    try {
      const result = await request("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          customer_id: activeCustomerId,
          channel: "Web",
          message,
          session_id: activeSessionId,
          active_product_id: state.activeProductId || null,
        }),
      });
      if (state.customerId !== activeCustomerId) return;
      pending.remove();
      const ticketId = result.ticket_created?.ticket_id || result.ticket_created?.ticket_code || "";
      addChatMessage(result.reply || "Cảm ơn bạn đã nhắn tin. Nhân viên sẽ sớm hỗ trợ bạn.", "staff", ticketId);
    } catch (error) {
      if (state.customerId !== activeCustomerId) return;
      pending.remove();
      addChatMessage(error.message, "staff");
    } finally {
      state.chatBusy = false;
      ui.sendChatButton.disabled = false;
      ui.chatInput.focus();
    }
  }

  async function resetStore() {
    if (!window.confirm("Khôi phục cửa hàng về dữ liệu ban đầu? Các thay đổi và đơn hàng mới sẽ được xóa.")) return;
    byId("resetButton").disabled = true;
    try {
      await request("/api/reset-db", { method: "POST" });
      setActiveProduct(null);
      state.cart.clear();
      state.productQuantities.clear();
      state.orderFilter = "all";
      document.querySelectorAll("[data-order-filter]").forEach((button) => {
        button.classList.toggle("active", button.dataset.orderFilter === "all");
      });
      ui.orderSuccess.hidden = true;
      await loadCustomers(state.customerId);
      const refreshes = [loadProducts(), loadOrders(), loadAddresses()];
      if (state.isSeller) refreshes.push(loadSellerData());
      await Promise.all(refreshes);
      showToast("Cửa hàng đã trở về dữ liệu ban đầu.");
    } catch (error) {
      showToast(error.message);
    } finally {
      byId("resetButton").disabled = false;
    }
  }

  document.querySelectorAll("[data-view]").forEach((button) => {
    button.addEventListener("click", () => navigate(button.dataset.view));
  });

  window.addEventListener("hashchange", () => {
    handleHashNavigation();
  });

  ui.customerSelect.addEventListener("change", () => changeCustomer(ui.customerSelect.value));
  ui.sellerLoginForm.addEventListener("submit", loginSeller);
  byId("sellerLoginClose").addEventListener("click", closeSellerLogin);
  ui.sellerLoginBackdrop.addEventListener("click", (event) => {
    if (event.target === ui.sellerLoginBackdrop) closeSellerLogin();
  });
  byId("sellerLogoutButton").addEventListener("click", () => {
    leaveSellerMode();
    showToast("Đã đăng xuất khỏi khu vực quản lý.");
  });
  document.querySelectorAll("[data-seller-tab]").forEach((button) => {
    button.addEventListener("click", () => setSellerSection(button.dataset.sellerTab));
  });
  document.querySelectorAll("[data-seller-tab-link]").forEach((button) => {
    button.addEventListener("click", () => setSellerSection(button.dataset.sellerTabLink));
  });
  byId("sellerProductForm").addEventListener("submit", createSellerProduct);
  ui.sellerProductsList.addEventListener("submit", updateSellerProduct);
  ui.sellerOrdersList.addEventListener("submit", updateSellerOrder);
  ui.sellerTicketsList.addEventListener("submit", updateSellerTicket);
  ui.productCommentForm.addEventListener("submit", submitProductComment);
  ui.clearActiveProduct.addEventListener("click", () => setActiveProduct(null));
  ui.chatSuggestions.addEventListener("click", (event) => {
    const button = event.target.closest("[data-question]");
    if (!button) return;
    ui.chatDrawer.hidden = false;
    ui.chatToggle.setAttribute("aria-expanded", "true");
    sendChat(null, button.dataset.question);
  });
  ui.askAboutActiveProduct.addEventListener("click", () => {
    if (!state.activeProductId) return;
    const drawer = ui.chatDrawer;
    drawer.hidden = false;
    ui.chatToggle.setAttribute("aria-expanded", "true");
    ui.chatInput.focus();
  });
  byId("closeProductDetail").addEventListener("click", closeProductDetails);
  ui.productSearch.addEventListener("input", renderProducts);
  ui.inStockOnly.addEventListener("change", renderProducts);
  ui.sortProducts.addEventListener("change", renderProducts);

  ui.productGrid.addEventListener("click", (event) => {
    const card = event.target.closest("[data-product-card]");
    if (
      card
      && !event.target.closest("[data-product-details]")
      && !event.target.closest("[data-quantity-action]")
      && !event.target.closest("[data-add-product]")
    ) {
      openProductDetails(String(card.dataset.productCard));
      return;
    }
    const detailButton = event.target.closest("[data-product-details]");
    if (detailButton) {
      openProductDetails(String(detailButton.dataset.productDetails));
      return;
    }
    const quantityButton = event.target.closest("[data-quantity-action]");
    if (quantityButton) {
      const delta = quantityButton.dataset.quantityAction === "increase" ? 1 : -1;
      setProductQuantity(String(quantityButton.dataset.productId), delta);
      return;
    }
    const addButton = event.target.closest("[data-add-product]");
    if (addButton) addProduct(String(addButton.dataset.addProduct));
  });

  ui.cartItems.addEventListener("click", (event) => {
    const viewButton = event.target.closest("[data-view]");
    if (viewButton) {
      navigate(viewButton.dataset.view);
      return;
    }
    const cartButton = event.target.closest("[data-cart-action]");
    if (cartButton) updateCart(String(cartButton.dataset.cartId), cartButton.dataset.cartAction);
  });

  ui.checkoutForm.addEventListener("submit", placeOrder);
  document.querySelectorAll("[data-order-filter]").forEach((button) => {
    button.addEventListener("click", () => {
      state.orderFilter = button.dataset.orderFilter;
      document.querySelectorAll("[data-order-filter]").forEach((filterButton) => {
        filterButton.classList.toggle("active", filterButton === button);
      });
      renderOrders();
    });
  });

  byId("refreshButton").addEventListener("click", () => refreshStore());
  byId("resetButton").addEventListener("click", resetStore);

  ui.chatToggle.addEventListener("click", () => {
    const open = ui.chatDrawer.hidden;
    ui.chatDrawer.hidden = !open;
    ui.chatToggle.setAttribute("aria-expanded", String(open));
    if (open) ui.chatInput.focus();
  });
  byId("closeChatButton").addEventListener("click", () => {
    ui.chatDrawer.hidden = true;
    ui.chatToggle.setAttribute("aria-expanded", "false");
    ui.chatToggle.focus();
  });
  ui.chatForm.addEventListener("submit", sendChat);
  ui.chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendChat();
    }
  });

  async function initialize() {
    const initialHash = window.location.hash.slice(1);
    try {
      await loadCustomers("");
      await Promise.all([loadProducts(), loadOrders(), loadAddresses()]);
      if (initialHash.startsWith("product/")) {
        handleHashNavigation();
      } else {
        navigate(
          ["store", "cart", "account"].includes(initialHash)
            ? initialHash
            : "store",
          { updateHash: false },
        );
      }
    } catch (error) {
      showToast(error.message);
    }
  }

  initialize();
})();
