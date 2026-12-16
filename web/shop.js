"use strict";

const $ = id => document.getElementById(id);
const state = { token: null, me: null, products: [], cart: [], category: "", query: "", sort: "newest", offset: 0, authMode: "login", checkoutKey: null };
let toastTimer;
try { state.cart = JSON.parse(localStorage.getItem("meridian-cart") || "[]").filter(x => typeof x.id === "string" && Number.isInteger(x.quantity) && x.quantity > 0); }
catch { state.cart = []; }

const money = value => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(value));
const date = value => new Date(value).toLocaleString();
function node(tag, className = "", text = "") { const item = document.createElement(tag); if (className) item.className = className; item.textContent = text; return item; }
function notice(text, error = false) { const item = $("notice"); item.textContent = text; item.classList.toggle("error", error); item.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => item.hidden = true, 4500); }
function errorText(body, status) { return typeof body?.detail === "string" ? body.detail : Array.isArray(body?.detail) ? body.detail.map(x => x.msg).join("; ") : `Request failed (${status})`; }
async function api(path, options = {}) {
  const headers = { ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }), ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}), ...options.headers };
  const response = await fetch(path, { ...options, headers });
  const body = await response.json().catch(() => null);
  if (!response.ok) { if (response.status === 401 && path !== "/api/shop/auth/login") { clearShopper(); } throw new Error(errorText(body, response.status)); }
  return body;
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });

function persistCart() { localStorage.setItem("meridian-cart", JSON.stringify(state.cart)); $("cart-count").textContent = state.cart.reduce((sum, item) => sum + item.quantity, 0); }
function addToCart(product) {
  if (product.stock < 1) return notice("This product is currently out of stock.", true);
  const line = state.cart.find(x => x.id === product.id);
  if (line) line.quantity = Math.min(product.stock, 20, line.quantity + 1);
  else state.cart.push({ id: product.id, title: product.title, price: Number(product.price), quantity: 1, stock: product.stock });
  state.checkoutKey = null; persistCart(); notice("Added to your bag.");
}
function productArt(product) {
  const art = node("div", "product-art");
  if (product.image_key) { const image = node("img"); image.src = `/api/shop/products/${product.id}/image`; image.alt = product.title; image.loading = "lazy"; art.append(image); }
  else art.append(node("span", "photo-missing", "Photo unavailable"));
  const image = art.querySelector("img");
  if (image) image.onerror = () => art.replaceChildren(node("span", "photo-missing", "Photo unavailable"));
  return art;
}
function card(product) {
  const item = node("article", "product-card"), body = node("div", "product-card-body"), actions = node("div", "product-card-actions");
  const seller = node("span", "seller", product.seller), title = node("h3", "", product.title), rating = node("span", "rating", Number(product.review_count) ? `★ ${Number(product.rating).toFixed(1)} (${product.review_count})` : "No reviews yet");
  const price = node("span", "price", money(product.price)); body.append(seller, title, rating, price);
  if (!product.stock) body.append(node("span", "stock", "Out of stock"));
  const view = node("button", "", "View details"); view.type = "button"; view.onclick = () => showProduct(product.id);
  const add = node("button", "", "Add to bag"); add.type = "button"; add.disabled = product.stock < 1; add.onclick = () => addToCart(product);
  const photo = button("", view.onclick, "photo-button");
  photo.setAttribute("aria-label", "View " + product.title);
  photo.append(productArt(product));
  actions.append(view, add);
  item.append(photo, body, actions);
  return item;
}

let catalogRequest = 0;
async function loadCategories() {
  const categories = await api("/api/shop/categories");
  const target = $("categories");
  target.replaceChildren();
  for (const {category} of [{category: ""}, ...categories]) {
    const filter = button(category || "All products", () => {
      state.category = category;
      loadCatalog();
    }, "");
    filter.dataset.category = category;
    filter.setAttribute("aria-pressed", String(category === state.category));
    target.append(filter);
  }
}

function resetSearch() {
  state.query = state.category = $("search").value = "";
  loadCatalog();
}

async function loadCatalog(append = false) {
  const current = ++catalogRequest;
  const grid = $("product-grid");
  const more = $("load-more");
  more.disabled = true;
  grid.setAttribute("aria-busy", "true");
  if (!append) {
    state.offset = 0;
    state.products = [];
    more.hidden = true;
    grid.replaceChildren(node("p", "empty-state", "Loading products…"));
  }
  for (const filter of $("categories").children) {
    filter.setAttribute("aria-pressed", String(filter.dataset.category === state.category));
  }
  $("collection-title").textContent = state.query ? `Results for “${state.query}”` : state.category || "Shop all products";
  const query = new URLSearchParams({ q: state.query, category: state.category, sort: state.sort, offset: String(state.offset), limit: "24" });
  try {
    const products = await api(`/api/shop/products?${query}`);
    if (current !== catalogRequest) return;
    if (!append) grid.replaceChildren();
    state.products.push(...products);
    for (const product of products) grid.append(card(product));
    if (!state.products.length) {
      const filtered = state.query || state.category;
      const empty = node("div", "empty-state");
      empty.append(node("h3", "", filtered ? "No matching products" : "No products available yet"));
      if (filtered) empty.append(button("Clear search and filters", resetSearch, "subtle-button"));
      else empty.append(node("p", "", "New listings will appear here as retailers publish them."));
      grid.append(empty);
    }
    state.offset += products.length;
    more.hidden = products.length < 24;
  } catch (error) {
    if (current !== catalogRequest) return;
    if (append) return notice("Couldn’t load more products. Try again.", true);
    const empty = node("div", "empty-state");
    empty.append(node("h3", "", "We couldn’t load the collection"), button("Try again", () => {
      loadCatalog();
      loadCategories().catch(() => notice("Categories unavailable.", true));
    }, "subtle-button"));
    grid.replaceChildren(empty);
  } finally {
    if (current === catalogRequest) {
      more.disabled = false;
      grid.removeAttribute("aria-busy");
    }
  }
}

function openDrawer(title) { $("drawer-title").textContent = title; $("drawer").hidden = false; $("overlay").hidden = false; document.body.classList.add("drawer-open"); $("drawer-close").focus(); }
function closeDrawer() { $("drawer").hidden = true; $("overlay").hidden = true; document.body.classList.remove("drawer-open"); }
function line(left, right = "") { const item = node("div", "line"), label = node("div"); label.append(node("strong", "", left)); if (right) item.append(label, node("span", "", right)); else item.append(label); return item; }
function button(text, onClick, className = "primary-button") { const item = node("button", className, text); item.type = "button"; item.onclick = onClick; return item; }
function needAccount() { if (state.token) return true; openAuth(); return false; }

function showCart() {
  openDrawer("Your bag"); const body = $("drawer-body"); body.replaceChildren();
  if (!state.cart.length) { body.append(node("p", "muted", "Your bag is empty. Explore the collection to find something you love.")); return; }
  for (const item of state.cart) {
    const row = line(item.title), controls = node("div", "quantity");
    controls.append(button("−", () => { item.quantity--; if (item.quantity < 1) state.cart = state.cart.filter(x => x !== item); state.checkoutKey = null; persistCart(); showCart(); }, ""), node("span", "", String(item.quantity)), button("+", () => { if (item.quantity < Math.min(item.stock, 20)) item.quantity++; state.checkoutKey = null; persistCart(); showCart(); }, ""));
    row.lastElementChild.append(node("small", "", money(item.price) + " each")); row.append(controls); body.append(row);
  }
  const total = state.cart.reduce((sum, item) => sum + item.price * item.quantity, 0);
  body.append(node("div", "total-line", `Total · ${money(total)}`), node("p", "muted", "Pay on delivery. We’ll confirm prices and availability at checkout."), button("Continue to checkout", showCheckout));
}

async function showProduct(id) {
  try {
    const product = await api(`/api/shop/products/${id}`), reviews = await api(`/api/shop/products/${id}/reviews`);
    openDrawer("Product details"); const body = $("drawer-body"); body.replaceChildren();
    const art = productArt(product); art.className = "product-detail-art";
    body.append(art, node("span", "eyebrow", product.category.toUpperCase()), node("h2", "", product.title), node("p", "muted", `Sold by ${product.seller}`), node("p", "detail-price", money(product.price)), node("p", "detail-description", product.description || "No description provided."));
    body.append(button(product.stock ? "Add to bag" : "Out of stock", () => addToCart(product)));
    body.lastElementChild.disabled = !product.stock;
    body.append(button("♡ Save to wishlist", async () => { if (!needAccount()) return; try { await api(`/api/shop/wishlist/${id}`, { method: "PUT" }); notice("Saved to your wishlist."); } catch (error) { notice(error.message, true); } }, "subtle-button"));
    body.append(node("h3", "", `Customer reviews (${reviews.length})`));
    if (!reviews.length) body.append(node("p", "muted", "No reviews yet."));
    for (const review of reviews) { const item = node("div", "order-card"); item.append(node("strong", "review-stars", "★".repeat(review.rating)), node("p", "", review.body || "Rated by a verified buyer."), node("small", "", review.name)); body.append(item); }
    if (state.token) {
      const form = node("form", "stack"); form.append(node("h3", "", "Write a review after delivery"));
      const select = node("select"); for (let score = 5; score >= 1; score--) { const option = node("option", "", `${score} stars`); option.value = score; select.append(option); }
      const text = node("textarea"); text.maxLength = 2000; text.placeholder = "What did you think?";
      form.append(select, text, button("Save review", async () => { try { await api(`/api/shop/products/${id}/review`, { method: "PUT", body: JSON.stringify({ rating: Number(select.value), body: text.value }) }); notice("Review saved."); showProduct(id); } catch (error) { notice(error.message, true); } })); body.append(form);
    }
  } catch (error) { notice(error.message, true); }
}

function clearShopper() {
  state.token = null;
  state.me = null;
  state.checkoutKey = null;
  $("account-label").textContent = "Sign in";
  closeDrawer();
}

async function enterShopper(session) {
  state.token = session.access_token;
  try {
    state.me = await api("/api/shop/me");
  } catch (error) {
    clearShopper();
    throw error;
  }
  $("account-label").textContent = "Account";
  $("auth-dialog").close();
  notice(`Welcome, ${state.me.name}.`);
}

function openAuth(mode = "login") {
  authMode(mode);
  $("auth-dialog").showModal();
}
function authMode(mode) {
  state.authMode = mode; const signup = mode === "signup";
  $("auth-heading").textContent = signup ? "Create a shopper account" : "Shopper sign-in";
  $("retailer-link").href = signup ? "/retailer#signup" : "/retailer";
  const password = $("customer-auth-form").elements.password;
  password.autocomplete = signup ? "new-password" : "current-password";
  password.minLength = signup ? 12 : 1;
  password.placeholder = signup ? "At least 12 characters" : "Your password";
  $("customer-name-label").querySelector("input").disabled = !signup;
  $("auth-message").classList.remove("error");
  $("auth-intro").textContent = signup ? "Create an account to save favorites and shop." : "Sign in to save favorites and place orders.";
  $("customer-name-label").hidden = !signup; $("customer-auth-form").elements.name.required = signup;
  $("auth-submit").textContent = signup ? "Create account" : "Sign in";
  $("auth-login-tab").classList.toggle("selected", !signup); $("auth-signup-tab").classList.toggle("selected", signup);
  $("auth-message").textContent = "";
}

async function showCheckout() {
  if (!needAccount()) return;
  try {
    const current = await Promise.all(state.cart.map(item => api("/api/shop/products/" + item.id)));
    current.forEach((product, index) => {
      state.cart[index].price = Number(product.price);
      state.cart[index].stock = product.stock;
    });
    persistCart();
    if (state.cart.some(item => item.quantity > item.stock)) {
      showCart();
      return notice("Stock changed. Adjust your bag before checking out.", true);
    }
    const addresses = await api("/api/shop/addresses"); openDrawer("Checkout"); const body = $("drawer-body"); body.replaceChildren();
    body.append(node("h3", "", "Delivery address"));
    const form = node("form", "stack"), select = node("select"); select.required = true;
    const placeholder = node("option", "", "Select an address"); placeholder.value = ""; select.append(placeholder);
    for (const address of addresses) { const option = node("option", "", `${address.recipient} · ${address.line1}, ${address.city}`); option.value = address.id; select.append(option); }
    if (addresses.length) select.value = addresses[0].id;
    form.append(select, node("p", "muted", "Payment method: cash on delivery."));
    const total = state.cart.reduce((sum, item) => sum + item.price * item.quantity, 0); form.append(node("div", "total-line", `Total · ${money(total)}`));
    const place = button("Place order", async () => {
      if (!select.value) return notice("Add and select a delivery address.", true);
      place.disabled = true;
      try {
        state.checkoutKey ||= crypto.randomUUID();
        const order = await post("/api/shop/checkout", { address_id: Number(select.value), lines: state.cart.map(x => ({ product_id: x.id, quantity: x.quantity, expected_price: x.price })), idempotency_key: state.checkoutKey, payment_method: "cod" });
        state.cart = []; state.checkoutKey = null; persistCart(); notice("Order placed successfully."); showOrder(order.id);
      } catch (error) { notice(error.message, true); place.disabled = false; }
    }); form.append(place); body.append(form);
    body.append(node("h3", "", "Add a new address"));
    const addressForm = node("form", "stack");
    for (const [name, label] of [["recipient","Full name"],["phone","Phone number"],["line1","Street address"],["city","City"],["region","State / region"],["postal_code","Postal code"]]) {
      const field = node("label", "", label), input = node("input"); input.name = name; input.required = true; field.append(input); addressForm.append(field);
    }
    addressForm.append(button("Save address", async () => {
      if (!addressForm.reportValidity()) return;
      try { await post("/api/shop/addresses", Object.fromEntries(new FormData(addressForm))); notice("Address saved."); showCheckout(); }
      catch (error) { notice(error.message, true); }
    }, "subtle-button")); body.append(addressForm);
  } catch (error) { notice(error.message, true); }
}

async function showOrders() {
  if (!needAccount()) return;
  try {
    const orders = await api("/api/shop/orders"); openDrawer("Your orders"); const body = $("drawer-body"); body.replaceChildren();
    if (!orders.length) { body.append(node("p", "muted", "No orders yet. Your purchases will appear here.")); return; }
    for (const order of orders) {
      const card = node("article", "order-card"); card.append(node("h3", "", `Order ${String(order.id).slice(0,8)}`), node("p", "", `${date(order.created_at)} · ${money(order.total)} · ${order.status}`), button("View order", () => showOrder(order.id), "")); body.append(card);
    }
  } catch (error) { notice(error.message, true); }
}

async function showOrder(id) {
  try {
    const order = await api(`/api/shop/orders/${id}`); openDrawer("Order details"); const body = $("drawer-body"); body.replaceChildren();
    body.append(node("p", "muted", `Order ${order.id} · ${date(order.created_at)}`), node("h2", "", `${money(order.active_item_total)} · ${order.status}`), node("p", "muted", "Original order total: " + money(order.total)), node("p", "muted", `Cash on delivery · ${order.address_snapshot.recipient}, ${order.address_snapshot.line1}, ${order.address_snapshot.city}`));
    for (const item of order.items) {
      const card = node("article", "order-card"); card.append(node("h3", "", item.title), node("p", "", `${item.seller} · ${item.quantity} × ${money(item.unit_price)} · ${item.status}`));
      if (item.status === "placed") card.append(button("Cancel this item", async () => {
        if (!confirm("Cancel this item?")) return;
        try { await post(`/api/shop/orders/${id}/items/${item.id}/cancel`, {}); await showOrder(id); }
        catch (error) { notice(error.message, true); }
      }, ""));
      if (item.status === "delivered") card.append(button("Request return", async () => { try { await post(`/api/shop/orders/${id}/items/${item.id}/return`, {}); notice("Return requested."); showOrder(id); } catch (error) { notice(error.message, true); } }, ""));
      body.append(card);
    }
    if (order.status === "placed") body.append(button("Cancel order", async () => { if (!confirm("Cancel this order and release its stock?")) return; try { await post(`/api/shop/orders/${id}/cancel`, {}); notice("Order cancelled."); showOrder(id); } catch (error) { notice(error.message, true); } }, "subtle-button"));
  } catch (error) { notice(error.message, true); }
}

async function showWishlist() {
  if (!needAccount()) return;
  try {
    const products = await api("/api/shop/wishlist"); openDrawer("Saved products"); const body = $("drawer-body"); body.replaceChildren();
    if (!products.length) { body.append(node("p", "muted", "Nothing saved yet. Tap the heart on a product you like.")); return; }
    for (const product of products) { const row = line(product.title, money(product.price)); row.append(button("View", () => showProduct(product.id), ""), button("Remove", async () => { try { await api(`/api/shop/wishlist/${product.id}`, { method: "DELETE" }); showWishlist(); } catch (error) { notice(error.message, true); } }, "")); body.append(row); }
  } catch (error) { notice(error.message, true); }
}

function showAccount() {
  if (!state.token) return openAuth();
  openDrawer("Shopper account"); const body = $("drawer-body"); body.replaceChildren();
  if (window.google?.accounts?.id && shopperGoogleReady) {
    const slot = node("div");
    body.append(node("p", "muted", "Link your matching Google account"), slot);
    window.google.accounts.id.renderButton(slot, {theme:"outline", text:"continue_with"});
  }
  body.append(node("h3", "", state.me?.name || "Shopper"), node("p", "muted", state.me?.email || ""), button("Your orders", showOrders), button("Saved products", showWishlist, "subtle-button"), button("Sign out", async () => { try { await api("/api/shop/auth/logout", { method: "POST" }); } catch {} clearShopper(); notice("Signed out."); }, "subtle-button"));
}

$("search-form").onsubmit = event => { event.preventDefault(); state.query = $("search").value.trim(); loadCatalog().catch(error => notice(error.message, true)); document.querySelector("#catalog").scrollIntoView({ behavior: "smooth" }); };
$("sort").onchange = event => { state.sort = event.target.value; loadCatalog().catch(error => notice(error.message, true)); };
$("load-more").onclick = () => loadCatalog(true).catch(error => notice(error.message, true));
$("cart-button").onclick = showCart; $("account-button").onclick = showAccount; $("wishlist-button").onclick = showWishlist; $("orders-button").onclick = showOrders;
$("drawer-close").onclick = closeDrawer; $("overlay").onclick = closeDrawer;
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !$("auth-dialog").open) closeDrawer();
});
$("auth-dialog").addEventListener("close", () => $("customer-auth-form").reset());
$("auth-close").onclick = () => $("auth-dialog").close();
$("auth-login-tab").onclick = () => authMode("login"); $("auth-signup-tab").onclick = () => authMode("signup");
$("customer-auth-form").onsubmit = async event => {
  event.preventDefault(); const data = Object.fromEntries(new FormData(event.target));
  try {
    if (state.authMode === "signup") {
      const result = await post("/api/shop/auth/signup", data); const target = $("auth-message"); target.textContent = result.message;
      if (result.verification_url) { const link = node("a", "", " Verify now (local)"); link.href = result.verification_url; target.append(link); }
    } else {
      await enterShopper(await post("/api/shop/auth/login", data));
    }
  } catch (error) { $("auth-message").textContent = error.message; $("auth-message").classList.add("error"); }
};

persistCart();
loadCatalog();
loadCategories().catch(() => notice("Categories unavailable.", true));
let shopperGoogleReady = false;
async function enableShopperGoogle() {
  const config = await api("/auth/config");
  if (!config.google_client_id) return;
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client";
  script.onload = () => {
    const googleId = window.google.accounts.id;
    googleId.initialize({client_id: config.google_client_id, callback: async ({credential}) => {
      try {
        if (state.token) {
          await post("/api/shop/auth/google/link", {credential});
          notice("Google account linked.");
        } else {
          const session = await post("/api/shop/auth/google", {credential});
          await enterShopper(session);
        }
      } catch (error) {
        if ($("auth-dialog").open) $("auth-message").textContent = error.message;
        else notice(error.message, true);
      }
    }});
    shopperGoogleReady = true;
    const slot = node("div");
    $("auth-message").before(slot);
    googleId.renderButton(slot, {theme:"outline", text:"continue_with"});
  };
  document.head.append(script);
}
enableShopperGoogle().catch(error => notice(error.message, true));
const verification = new URLSearchParams(location.hash.slice(1)).get("verify");
if (verification && location.pathname === "/") {
  // Older organization verification links use the original root path.
  location.replace("/retailer" + location.hash);
} else if (verification) {
  post("/api/shop/auth/verify", { token: verification })
    .then(() => {
      openAuth();
      $("auth-message").textContent = "Email verified. Sign in to shop.";
    })
    .catch(error => notice(error.message, true))
    .finally(() => history.replaceState(null, "", "/shop"));
} else if (["#login", "#signup"].includes(location.hash)) {
  openAuth(location.hash.slice(1));
  history.replaceState(null, "", location.pathname);
}
