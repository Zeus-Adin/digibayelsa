const products = [
  { name: "Farm-fresh garden eggs", shop: "Aunty Rose's Produce", price: 1800, category: "Fresh food", market: "Swali Markets", image: "https://images.unsplash.com/photo-1518977676601-b53f82aba655?auto=format&fit=crop&w=700&q=80", alt: "Fresh purple and white garden eggs" },
  { name: "Handwoven everyday basket", shop: "Weave & Wonder", price: 6500, category: "Home & living", market: "Kpansia Market", image: "https://images.unsplash.com/photo-1600210492486-724fe5c67fb0?auto=format&fit=crop&w=700&q=80", alt: "Natural home furnishings in a warm interior" },
  { name: "Bright days Ankara shirt", shop: "Mimi's Stitch House", price: 12500, category: "Fashion", market: "Kpansia Market", image: "https://images.unsplash.com/photo-1529139574466-a303027c1d8b?auto=format&fit=crop&w=700&q=80", alt: "Colourful contemporary fashion" },
  { name: "Small-batch ginger drink", shop: "The Garden Pour", price: 2200, category: "Food & drink", market: "Swali Markets", image: "https://images.unsplash.com/photo-1546173159-315724a31696?auto=format&fit=crop&w=700&q=80", alt: "Freshly made fruit and ginger drink" },
  { name: "Sun-ripened sweet oranges", shop: "Aunty Rose's Produce", price: 3000, category: "Fresh food", market: "Swali Markets", image: "https://images.unsplash.com/photo-1547514701-42782101795e?auto=format&fit=crop&w=700&q=80", alt: "Fresh ripe oranges" },
  { name: "Palm-woven table mat", shop: "Weave & Wonder", price: 4200, category: "Home & living", market: "Kpansia Market", image: "https://images.unsplash.com/photo-1600210492486-724fe5c67fb0?auto=format&fit=crop&w=700&q=80", alt: "Warm natural home decor" },
  { name: "Custom-made leather sandals", shop: "Tomi Leatherworks", price: 18000, category: "Fashion", market: "Kpansia Market", image: "https://images.unsplash.com/photo-1543163521-1bf539c55dd2?auto=format&fit=crop&w=700&q=80", alt: "Handmade leather sandals" },
  { name: "Freshly baked coconut buns", shop: "Mama T's Kitchen", price: 1500, category: "Food & drink", market: "Swali Markets", image: "https://images.unsplash.com/photo-1509440159596-0249088772ff?auto=format&fit=crop&w=700&q=80", alt: "Freshly baked golden bread" }
];

const grid = document.querySelector("#product-grid");
const searchInput = document.querySelector("#search-input");
const emptyState = document.querySelector("#empty-state");
const listingDialog = document.querySelector("#listing-dialog");
const authDialog = document.querySelector("#auth-dialog");
const authButton = document.querySelector("#auth-button");
const logoutButton = document.querySelector("#logout-button");
const mobileNavToggle = document.querySelector("#mobile-nav-toggle");
const mainNav = document.querySelector("#main-nav");
let activeCategory = "All";
let activeMarket = "";
let toastTimer;
let currentUser = null;
let markets = [];
let previewUrls = [];
let pendingListing = false;
const TARGET_IMAGE_BYTES = 100 * 1024;
const MAX_SOURCE_IMAGE_BYTES = 20 * 1024 * 1024;
const MAX_IMAGE_DIMENSION = 1600;

function formatPrice(price) {
  return `₦${Number(price).toLocaleString("en-NG")}`;
}

function formatStorage(bytes) {
  const size = Number(bytes) || 0;
  return size < 1024 * 1024
    ? `${Math.round(size / 1024)} KB`
    : `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function planLabel(plan) {
  return { Basic: "Basic", Pro: "Professional", Business: "Business / Premium" }[plan] || plan;
}

function profileStorageText(profile) {
  return `${formatStorage(profile.storage_used_bytes)} of ${formatStorage(profile.storage_limit_bytes)} used · ${planLabel(profile.plan)} plan`;
}

function showToast(message) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("show"), 3200);
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || `Request failed (${response.status}).`);
    error.code = result.code;
    error.used_bytes = result.used_bytes;
    error.limit_bytes = result.limit_bytes;
    error.requested_bytes = result.requested_bytes;
    throw error;
  }
  return result;
}

function renderProducts() {
  const query = searchInput.value.trim().toLocaleLowerCase();
  const matching = products.filter((product) => {
    const matchesText = !query || `${product.name} ${product.shop} ${product.category}`.toLocaleLowerCase().includes(query);
    const matchesCategory = activeCategory === "All" || product.category === activeCategory;
    const matchesMarket = !activeMarket || product.market === activeMarket;
    return matchesText && matchesCategory && matchesMarket;
  });

  grid.replaceChildren(...matching.map((product) => {
    const card = document.createElement("article");
    card.className = "product-card";
    const imageUrls = Array.isArray(product.images) && product.images.length
      ? product.images
      : [product.image];
    const gallery = document.createElement("div");
    gallery.className = "product-gallery";
    const img = document.createElement("img");
    img.className = "product-image";
    img.src = imageUrls[0];
    img.alt = product.alt || product.name;
    img.loading = "lazy";
    img.addEventListener("error", () => {
      const placeholder = document.createElement("div");
      placeholder.className = "product-image-placeholder";
      placeholder.setAttribute("aria-label", product.name);
      placeholder.textContent = "✿";
      img.replaceWith(placeholder);
    }, { once: true });
    gallery.append(img);
    if (imageUrls.length > 1) {
      const thumbnails = document.createElement("div");
      thumbnails.className = "product-thumbnails";
      imageUrls.forEach((imageUrl, index) => {
        const button = document.createElement("button");
        button.className = "product-thumbnail";
        button.type = "button";
        button.setAttribute("aria-label", `Show photo ${index + 1} of ${imageUrls.length} for ${product.name}`);
        button.setAttribute("aria-pressed", String(index === 0));
        const thumbnail = document.createElement("img");
        thumbnail.src = imageUrl;
        thumbnail.alt = "";
        thumbnail.loading = "lazy";
        button.append(thumbnail);
        button.addEventListener("click", () => {
          img.src = imageUrl;
          img.alt = `${product.name}, photo ${index + 1}`;
          thumbnails.querySelectorAll(".product-thumbnail").forEach((item) => {
            item.setAttribute("aria-pressed", String(item === button));
          });
        });
        thumbnails.append(button);
      });
      gallery.append(thumbnails);
    }

    const details = document.createElement("div");
    details.className = "product-details";
    const shop = document.createElement("p");
    shop.className = "product-shop";
    shop.textContent = [product.shop, product.market, product.street, product.town].filter(Boolean).join(" · ");
    const title = document.createElement("h3");
    title.className = "product-title";
    title.textContent = product.name;
    const bottom = document.createElement("div");
    bottom.className = "product-bottom";
    const price = document.createElement("span");
    price.className = "product-price";
    price.textContent = formatPrice(product.price);
    const save = document.createElement("button");
    save.className = "save-button";
    save.type = "button";
    save.setAttribute("aria-label", `Save ${product.name}`);
    save.setAttribute("aria-pressed", "false");
    save.textContent = "♡";
    save.addEventListener("click", () => {
      const saved = save.getAttribute("aria-pressed") !== "true";
      save.setAttribute("aria-pressed", String(saved));
      save.classList.toggle("saved", saved);
      save.textContent = saved ? "♥" : "♡";
    });
    bottom.append(price, save);
    details.append(shop, title, bottom);
    card.append(gallery, details);
    return card;
  }));
  emptyState.hidden = matching.length > 0;
  document.querySelector('.category-chip[data-category="All"] span').textContent = String(products.length);
}

function addMarketOption(select, market) {
  const option = document.createElement("option");
  option.value = String(market.id);
  option.textContent = market.name;
  select.append(option);
}

function renderMarkets() {
  const marketGrid = document.querySelector("#market-grid");
  const icons = ["✿", "⌂", "◎", "✦"];
  const cards = markets.map((market, index) => {
    const button = document.createElement("button");
    button.className = `market-card market-card-${index % 3}`;
    button.type = "button";
    button.dataset.market = market.name;
    const icon = document.createElement("span");
    icon.className = "market-icon";
    icon.textContent = icons[index % icons.length];
    const copy = document.createElement("span");
    copy.className = "market-card-copy";
    const title = document.createElement("strong");
    title.textContent = market.name;
    const subtitle = document.createElement("small");
    subtitle.textContent = "Local shops and everyday finds";
    copy.append(title, subtitle);
    const arrow = document.createElement("span");
    arrow.className = "arrow-circle";
    arrow.textContent = "↗";
    button.append(icon, copy, arrow);
    button.addEventListener("click", () => {
      activeMarket = activeMarket === market.name ? "" : market.name;
      searchInput.value = "";
      renderProducts();
      document.querySelector("#shops").scrollIntoView({ behavior: "smooth" });
      showToast(activeMarket ? `Showing shops in ${activeMarket}` : "Showing all local shops");
    });
    return button;
  });
  const nearby = document.createElement("button");
  nearby.className = "market-card market-card-nearby";
  nearby.type = "button";
  nearby.innerHTML = '<span class="market-icon">◎</span><span class="market-card-copy"><strong>Shops near you</strong><small>Explore your neighbourhood</small></span><span class="arrow-circle">↗</span>';
  nearby.addEventListener("click", () => {
    activeMarket = "";
    searchInput.value = "";
    renderProducts();
    document.querySelector("#shops").scrollIntoView({ behavior: "smooth" });
  });
  marketGrid.replaceChildren(...cards, nearby);

  const registerMarket = document.querySelector("#register-market");
  const shopMarket = document.querySelector("#shop-market");
  registerMarket.replaceChildren(new Option("Independent shop", ""));
  shopMarket.replaceChildren(new Option("Independent shop", ""));
  markets.forEach((market) => {
    addMarketOption(registerMarket, market);
    addMarketOption(shopMarket, market);
  });
}

function updateHeader() {
  const dashboardLink = document.querySelector("#dashboard-link");
  const mobileDashboardLink = document.querySelector("#mobile-dashboard-link");
  const mobileLogoutButton = document.querySelector("#mobile-logout-button");
  if (!currentUser) {
    authButton.textContent = "Sign in";
    logoutButton.hidden = true;
    dashboardLink.hidden = true;
    mobileDashboardLink.hidden = true;
    mobileLogoutButton.hidden = true;
    return;
  }
  authButton.textContent = currentUser.username;
  logoutButton.hidden = false;
  dashboardLink.hidden = currentUser.role !== "admin";
  mobileDashboardLink.hidden = currentUser.role !== "admin";
  mobileLogoutButton.hidden = false;
}

function setAuthMode(mode) {
  const registering = mode === "register";
  document.querySelector("#login-form").hidden = registering;
  document.querySelector("#register-form").hidden = !registering;
  document.querySelector("#show-login").classList.toggle("selected", !registering);
  document.querySelector("#show-register").classList.toggle("selected", registering);
  document.querySelector("#auth-heading").textContent = registering ? "Create your shop" : "Sign in to your shop";
}

function openAuth(mode) {
  setAuthMode(mode);
  if (!authDialog.open) authDialog.showModal();
}

function closeMobileNav() {
  mainNav.classList.remove("is-open");
  mobileNavToggle.setAttribute("aria-expanded", "false");
  mobileNavToggle.setAttribute("aria-label", "Open navigation menu");
}

mobileNavToggle.addEventListener("click", () => {
  if (mobileNavToggle.getAttribute("aria-expanded") === "true") {
    closeMobileNav();
    return;
  }
  mainNav.classList.add("is-open");
  mobileNavToggle.setAttribute("aria-expanded", "true");
  mobileNavToggle.setAttribute("aria-label", "Close navigation menu");
});
mainNav.querySelectorAll("a").forEach((link) => {
  link.addEventListener("click", closeMobileNav);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeMobileNav();
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".topbar")) closeMobileNav();
});

function openListing() {
  if (!currentUser || currentUser.role !== "business") {
    pendingListing = true;
    openAuth("register");
    return;
  }
  const profile = currentUser.profile;
  if (!profile || !profile.active || profile.suspended) {
    showToast("This business profile cannot upload right now. Contact an administrator.");
    return;
  }
  document.querySelector("#upload-usage").textContent = profileStorageText(profile);
  document.querySelector("#upgrade-prompt").hidden = true;
  document.querySelector("#shop-market").value = profile.market_id == null ? "" : String(profile.market_id);
  document.querySelector("#location-consent").checked = false;
  document.querySelector("#pin-shop-location").disabled = true;
  renderShopLocation();
  listingDialog.showModal();
}

function renderShopLocation() {
  const location = currentUser && currentUser.profile && currentUser.profile.location;
  const status = document.querySelector("#shop-location-status");
  status.textContent = location
    ? `Pinned near ${location.town}. Your exact coordinates are private to you and administrators.`
    : "No town pinned yet.";
  document.querySelector("#remove-shop-location").hidden = !location;
}

async function loadMarkets() {
  markets = await requestJson("/api/markets");
  renderMarkets();
}

async function loadSavedProducts() {
  const savedProducts = await requestJson("/api/products");
  savedProducts.forEach((product) => {
    if (!products.some((existing) => existing.id === product.id)) products.unshift(product);
  });
  renderProducts();
}

async function loadSession() {
  const response = await requestJson("/api/auth/me");
  currentUser = response.user;
  updateHeader();
}

function openSellFlow() {
  closeMobileNav();
  if (currentUser && currentUser.role === "business") return openListing();
  if (currentUser && currentUser.role === "admin") return window.location.assign("/admin.html");
  pendingListing = true;
  openAuth("register");
}

document.querySelectorAll("#sell-button, #mobile-sell-button, #banner-sell-button").forEach((button) => {
  button.addEventListener("click", openSellFlow);
});
authButton.addEventListener("click", () => {
  if (currentUser && currentUser.role === "business") return openListing();
  if (currentUser && currentUser.role === "admin") return window.location.assign("/admin.html");
  openAuth("login");
});
document.querySelector("#close-auth").addEventListener("click", () => authDialog.close());
authDialog.addEventListener("click", (event) => {
  if (event.target === authDialog) authDialog.close();
});
document.querySelector("#show-login").addEventListener("click", () => setAuthMode("login"));
document.querySelector("#show-register").addEventListener("click", () => setAuthMode("register"));
document.querySelector("#close-dialog").addEventListener("click", () => listingDialog.close());
listingDialog.addEventListener("click", (event) => {
  if (event.target === listingDialog) listingDialog.close();
});
document.querySelectorAll("#shops .category-chip").forEach((button) => {
  button.addEventListener("click", () => {
    activeCategory = button.dataset.category;
    document.querySelectorAll("#shops .category-chip").forEach((chip) => chip.classList.toggle("selected", chip === button));
    renderProducts();
  });
});
searchInput.addEventListener("input", renderProducts);
document.querySelector("#search-button").addEventListener("click", renderProducts);
searchInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") renderProducts();
});
document.querySelector("#location-button").addEventListener("click", () => showToast("Location selection will be available soon."));
document.querySelector("#location-consent").addEventListener("change", (event) => {
  document.querySelector("#pin-shop-location").disabled = !event.currentTarget.checked;
});

document.querySelector("#pin-shop-location").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  if (!document.querySelector("#location-consent").checked) return;
  if (!navigator.geolocation) {
    showToast("This browser does not support shop location pinning.");
    return;
  }
  button.disabled = true;
  button.textContent = "Finding your location…";
  try {
    const position = await new Promise((resolve, reject) => {
      navigator.geolocation.getCurrentPosition(resolve, reject, {
        enableHighAccuracy: false,
        maximumAge: 60_000,
        timeout: 15_000,
      });
    });
    const result = await requestJson("/api/profile/location", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        latitude: position.coords.latitude,
        longitude: position.coords.longitude,
        consent: true,
      }),
    });
    currentUser = result.user;
    renderShopLocation();
    showToast(`Your shop is now pinned near ${currentUser.profile.location.town}.`);
  } catch (error) {
    const message = error && typeof error.code === "number"
      ? error.code === 1
        ? "Location permission was denied. Allow location access in your browser to continue."
        : error.code === 3
          ? "Finding your location timed out. Please try again."
          : "Your location could not be determined. Please try again."
      : error.message;
    showToast(message);
  } finally {
    document.querySelector("#location-consent").checked = false;
    button.disabled = true;
    button.textContent = "Pin current location";
  }
});

document.querySelector("#remove-shop-location").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await requestJson("/api/profile/location", { method: "DELETE" });
    currentUser = result.user;
    renderShopLocation();
    showToast("Your shop location pin was removed.");
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const result = await requestJson("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    currentUser = result.user;
    updateHeader();
    authDialog.close();
    form.reset();
    if (currentUser.role === "admin") return window.location.assign("/admin.html");
    if (pendingListing) {
      pendingListing = false;
      openListing();
    }
  } catch (error) {
    showToast(error.message);
  }
});

document.querySelector("#register-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const result = await requestJson("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    currentUser = result.user;
    updateHeader();
    authDialog.close();
    form.reset();
    if (pendingListing) {
      pendingListing = false;
      openListing();
    } else {
      showToast("Your shop is ready with 5 MB of photo storage.");
    }
  } catch (error) {
    showToast(error.message);
  }
});

document.querySelector("#save-shop-market").addEventListener("click", async () => {
  try {
    const result = await requestJson("/api/profile/market", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ market_id: document.querySelector("#shop-market").value || null }),
    });
    currentUser = result.user;
    document.querySelector("#upload-usage").textContent =
      profileStorageText(currentUser.profile);
    showToast("Shop market connection updated.");
  } catch (error) {
    showToast(error.message);
  }
});

async function signOut() {
  closeMobileNav();
  try {
    await requestJson("/api/auth/logout", { method: "POST" });
    currentUser = null;
    updateHeader();
    showToast("You have signed out.");
  } catch (error) {
    showToast(error.message);
  }
}

logoutButton.addEventListener("click", signOut);
document.querySelector("#mobile-logout-button").addEventListener("click", signOut);

const imageInput = document.querySelector("#product-image");
const imagePreviewList = document.querySelector("#image-preview-list");
const uploadLabel = document.querySelector("#upload-label");

function canvasToBlob(canvas, mimeType, quality) {
  return new Promise((resolve) => canvas.toBlob(resolve, mimeType, quality));
}

function drawScaledImage(bitmap, maxDimension, mimeType) {
  const scale = Math.min(1, maxDimension / bitmap.width, maxDimension / bitmap.height);
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Could not prepare this photo for upload.");
  if (mimeType === "image/jpeg") {
    context.fillStyle = "#fff";
    context.fillRect(0, 0, width, height);
  }
  context.drawImage(bitmap, 0, 0, width, height);
  return canvas;
}

async function compressProductImage(file) {
  const bitmap = await createImageBitmap(file);
  try {
    if (file.size <= TARGET_IMAGE_BYTES
        && Math.max(bitmap.width, bitmap.height) <= MAX_IMAGE_DIMENSION) {
      return file;
    }

    let maxDimension = MAX_IMAGE_DIMENSION;
    let compressed;
    while (true) {
      let mimeType = "image/webp";
      let canvas = drawScaledImage(bitmap, maxDimension, mimeType);
      let firstBlob = await canvasToBlob(canvas, mimeType, 0.82);
      if (!firstBlob) throw new Error("Could not compress a selected photo.");
      if (firstBlob.type !== mimeType) {
        mimeType = "image/jpeg";
        canvas = drawScaledImage(bitmap, maxDimension, mimeType);
        firstBlob = await canvasToBlob(canvas, mimeType, 0.82);
      }
      if (!firstBlob || firstBlob.type !== mimeType) {
        throw new Error("This browser could not compress a selected photo.");
      }
      compressed = firstBlob;
      if (compressed.size <= TARGET_IMAGE_BYTES) return compressed;

      for (const quality of [0.74, 0.66, 0.58]) {
        compressed = await canvasToBlob(canvas, mimeType, quality);
        if (!compressed || compressed.type !== mimeType) {
          throw new Error("This browser could not compress a selected photo.");
        }
        if (compressed.size <= TARGET_IMAGE_BYTES) return compressed;
      }
      if (maxDimension <= 720) return compressed;
      maxDimension = Math.max(720, Math.round(maxDimension * 0.82));
    }
  } finally {
    bitmap.close();
  }
}

function resetImagePreview() {
  previewUrls.forEach((url) => URL.revokeObjectURL(url));
  previewUrls = [];
  imagePreviewList.replaceChildren();
  imagePreviewList.hidden = true;
  const fileLabel = document.createElement("strong");
  fileLabel.textContent = "Choose 1–3 photos";
  const sizeLabel = document.createElement("small");
  sizeLabel.textContent = "PNG, JPG or WebP";
  uploadLabel.replaceChildren(fileLabel, sizeLabel);
}

imageInput.addEventListener("change", () => {
  const files = Array.from(imageInput.files || []);
  if (!files.length) {
    resetImagePreview();
    return;
  }
  if (files.length > 3) {
    imageInput.value = "";
    resetImagePreview();
    showToast("Choose no more than 3 photos per product.");
    return;
  }
  const invalidType = files.some((file) => !["image/png", "image/jpeg", "image/webp"].includes(file.type));
  if (invalidType) {
    imageInput.value = "";
    resetImagePreview();
    showToast("Choose PNG, JPEG, or WebP photos.");
    return;
  }
  if (files.some((file) => file.size > MAX_SOURCE_IMAGE_BYTES)) {
    imageInput.value = "";
    resetImagePreview();
    showToast("Each original photo must be 20 MB or smaller.");
    return;
  }
  resetImagePreview();
  imagePreviewList.hidden = false;
  files.forEach((file) => {
    const url = URL.createObjectURL(file);
    previewUrls.push(url);
    const preview = document.createElement("img");
    preview.src = url;
    preview.alt = "";
    preview.title = file.name;
    imagePreviewList.append(preview);
  });
  const fileLabel = document.createElement("strong");
  fileLabel.textContent = `${files.length} photo${files.length === 1 ? "" : "s"} selected`;
  const sizeLabel = document.createElement("small");
  sizeLabel.textContent = "Compressed to about 100 KB each";
  uploadLabel.replaceChildren(fileLabel, sizeLabel);
});

document.querySelector("#listing-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const submitButton = form.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  submitButton.textContent = "Compressing photos…";
  try {
    const formData = new FormData(form);
    const selectedFiles = Array.from(imageInput.files || []);
    formData.delete("productImage");
    for (let index = 0; index < selectedFiles.length; index += 1) {
      const file = selectedFiles[index];
      const compressed = await compressProductImage(file);
      const extension = compressed.type === "image/webp" ? "webp"
        : compressed.type === "image/png" ? "png" : "jpg";
      formData.append("productImage", compressed, `product-photo-${index + 1}.${extension}`);
    }
    submitButton.textContent = "Saving product…";
    const result = await requestJson("/api/products", {
      method: "POST",
      body: formData,
    });
    products.unshift(result);
    currentUser.profile.storage_used_bytes = result.storage_used_bytes;
    document.querySelector("#upload-usage").textContent = profileStorageText(currentUser.profile);
    renderProducts();
    listingDialog.close();
    form.reset();
    resetImagePreview();
    showToast("Product and photos saved to your shop.");
    document.querySelector("#shops").scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    if (error.code === "storage_limit_reached") {
      const prompt = document.querySelector("#upgrade-prompt");
      prompt.textContent =
        `Your shop has used ${formatStorage(error.used_bytes)} of ${formatStorage(error.limit_bytes)}. Upgrade to Professional (20 MB) or Business / Premium (100 MB) by contacting the marketplace administrator.`;
      prompt.hidden = false;
    } else {
      showToast(error.message);
    }
  } finally {
    submitButton.disabled = false;
    submitButton.innerHTML = 'Add product <span>→</span>';
  }
});

document.querySelectorAll("#shops .category-chip").forEach((chip) => {
  if (chip.dataset.category === "All") chip.querySelector("span").textContent = "8";
});
renderProducts();
Promise.all([loadMarkets(), loadSavedProducts(), loadSession()]).catch((error) => showToast(error.message));
