const DIRECTORIES = {
  shop: {
    label: "Shop",
    kicker: "Your shop",
    heading: "Manage your products",
    lead: "Add new products, update prices, replace photos, or remove items customers should no longer see.",
    listings: "Your products",
    add: "Add a product",
    edit: "Edit product",
    nameLabel: "Product name",
    photoLabel: "Product photos",
    categories: ["Fresh food", "Home & living", "Fashion", "Food & drink", "Services"],
  },
  hotel: {
    label: "Hotel",
    kicker: "Your hotel",
    heading: "Manage your rooms and offers",
    lead: "Add rooms, dining, or event offers, then keep photos and prices up to date.",
    listings: "Your hotel listings",
    add: "Add a room or offer",
    edit: "Edit hotel listing",
    nameLabel: "Room or offer name",
    photoLabel: "Hotel photos",
    categories: ["Rooms", "Dining", "Events", "Services"],
  },
  fast_food: {
    label: "Fast food",
    kicker: "Your kitchen",
    heading: "Manage your menu",
    lead: "Add meals, drinks, and combos, then update prices or photos whenever the menu changes.",
    listings: "Your menu",
    add: "Add a meal",
    edit: "Edit menu item",
    nameLabel: "Meal or menu item",
    photoLabel: "Meal photos",
    categories: ["Meals", "Drinks", "Combos", "Sides"],
  },
  school: {
    label: "School",
    kicker: "Your school",
    heading: "Manage school listings",
    lead: "Add pictures, programmes, and admissions details. Use 0 when a fee is available on request.",
    listings: "Your school listings",
    add: "Add pictures or a programme",
    edit: "Edit school listing",
    nameLabel: "Picture or programme name",
    photoLabel: "School pictures",
    categories: ["Programmes", "Facilities", "Activities", "Admissions"],
  },
};

const TARGET_IMAGE_BYTES = 100 * 1024;
const MAX_SOURCE_IMAGE_BYTES = 20 * 1024 * 1024;
const MAX_IMAGE_DIMENSION = 1600;

let currentUser = null;
let listings = [];
let markets = [];
let pendingDeleteId = null;
let previewUrls = [];
let toastTimer;

const gate = document.querySelector("#dashboard-gate");
const app = document.querySelector("#dashboard-app");
const editor = document.querySelector("#listing-editor");
const deleteDialog = document.querySelector("#delete-dialog");
const imageInput = document.querySelector("#editor-image");
const previewList = document.querySelector("#editor-preview-list");
const uploadLabel = document.querySelector("#editor-upload-label");

function formatPrice(price) {
  const amount = Number(price);
  if (!amount) return "Fee on request";
  return `₦${amount.toLocaleString("en-NG")}`;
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

function toast(message) {
  const element = document.querySelector("#toast");
  element.textContent = message;
  element.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => element.classList.remove("show"), 3200);
}

async function api(url, options) {
  const response = await fetch(url, options);
  let result;
  try {
    result = await response.json();
  } catch (error) {
    throw new Error("The marketplace could not be reached. Please try again.");
  }
  if (!response.ok) {
    const error = new Error(result.error || `Request failed (${response.status}).`);
    error.code = result.code;
    error.used_bytes = result.used_bytes;
    error.limit_bytes = result.limit_bytes;
    throw error;
  }
  return result;
}

function directoryConfig() {
  const directory = (currentUser && currentUser.profile && currentUser.profile.directory) || "shop";
  return DIRECTORIES[directory] || DIRECTORIES.shop;
}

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
    if (file.size <= TARGET_IMAGE_BYTES && Math.max(bitmap.width, bitmap.height) <= MAX_IMAGE_DIMENSION) {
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

function resetPreview() {
  previewUrls.forEach((url) => URL.revokeObjectURL(url));
  previewUrls = [];
  previewList.replaceChildren();
  previewList.hidden = true;
  uploadLabel.innerHTML = "<strong>Choose 1–3 photos</strong><small>PNG, JPG or WebP</small>";
}

function fillCategories(selected) {
  const select = document.querySelector("#editor-category");
  const categories = directoryConfig().categories;
  select.replaceChildren(...categories.map((category) => {
    const option = document.createElement("option");
    option.value = category;
    option.textContent = category;
    return option;
  }));
  if (selected && categories.includes(selected)) select.value = selected;
}

function renderStats() {
  const profile = currentUser.profile;
  const config = directoryConfig();
  document.querySelector("#dashboard-kicker").textContent = config.kicker;
  document.querySelector("#dashboard-heading").textContent = config.heading;
  document.querySelector("#dashboard-lead").textContent = config.lead;
  document.querySelector("#listings-heading").textContent = config.listings;
  document.querySelector("#stat-listings").textContent = String(listings.length);
  document.querySelector("#listing-count").textContent = String(listings.length);
  document.querySelector("#stat-storage").textContent = formatStorage(profile.storage_used_bytes);
  document.querySelector("#stat-storage-note").textContent =
    `${formatStorage(profile.storage_used_bytes)} of ${formatStorage(profile.storage_limit_bytes)} · ${planLabel(profile.plan)}`;
  const approved = profile.approved !== false && currentUser.approved !== false;
  document.querySelector("#approval-banner").hidden = approved;
  document.querySelector("#stat-status").textContent = approved ? (profile.verified ? "Verified" : "Approved") : "Pending";
  document.querySelector("#stat-status-note").textContent = approved
    ? (profile.email_verified ? "Email confirmed" : "Confirm the email sent at registration")
    : "Waiting for admin approval";
  const town = profile.location && profile.location.town;
  document.querySelector("#stat-town").textContent = town || "Not pinned";
  document.querySelector("#profile-name").textContent = profile.business_name;
  document.querySelector("#profile-type").textContent = config.label;
  document.querySelector("#profile-phone").textContent = profile.phone || "—";
  document.querySelector("#profile-email").textContent = profile.email || currentUser.email || "—";
  document.querySelector("#profile-market").textContent = profile.market || "Independent shop";
  document.querySelector("#profile-market-row").hidden = profile.directory !== "shop";
  document.querySelector("#dashboard-market-form").hidden = profile.directory !== "shop";
  document.querySelector("#profile-contact").textContent =
    `${profile.business_name} is listed as a ${config.label.toLowerCase()} on DigiBayelsa.`;
}

function renderListings() {
  const query = document.querySelector("#listing-search").value.trim().toLocaleLowerCase();
  const visible = listings.filter((item) => {
    const haystack = `${item.name} ${item.category} ${item.price}`.toLocaleLowerCase();
    return !query || haystack.includes(query);
  });
  const list = document.querySelector("#owner-listing-list");
  document.querySelector("#owner-empty").hidden = listings.length > 0;
  list.replaceChildren(...visible.map((item) => {
    const card = document.createElement("article");
    card.className = "owner-listing";
    if (item.image) {
      const image = document.createElement("img");
      image.src = item.image;
      image.alt = item.name;
      card.append(image);
    } else {
      const fallback = document.createElement("div");
      fallback.className = "owner-listing-fallback";
      fallback.textContent = item.name.slice(0, 1);
      card.append(fallback);
    }
    const copy = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = item.name;
    const meta = document.createElement("p");
    meta.textContent = `${item.category} · ${formatPrice(item.price)}`;
    copy.append(title, meta);
    const actions = document.createElement("div");
    actions.className = "owner-listing-actions";
    const edit = document.createElement("button");
    edit.className = "ghost-button";
    edit.type = "button";
    edit.textContent = "Edit";
    edit.addEventListener("click", () => openEditor(item));
    const remove = document.createElement("button");
    remove.className = "text-button";
    remove.type = "button";
    remove.textContent = "Delete";
    remove.addEventListener("click", () => openDelete(item));
    actions.append(edit, remove);
    card.append(copy, actions);
    return card;
  }));
}

function showDashboard() {
  gate.hidden = true;
  app.hidden = false;
  document.querySelector("#dashboard-identity").hidden = false;
  document.querySelector("#dashboard-logout").hidden = false;
  document.querySelector("#dashboard-username").textContent = currentUser.username;
  renderStats();
  renderListings();
}

function showGate() {
  gate.hidden = false;
  app.hidden = true;
  document.querySelector("#dashboard-identity").hidden = true;
  document.querySelector("#dashboard-logout").hidden = true;
}

async function loadDashboard() {
  const session = await api("/api/auth/me");
  if (!session.user) {
    currentUser = null;
    showGate();
    return;
  }
  if (session.user.role === "admin") {
    window.location.assign("/admin.html");
    return;
  }
  const data = await api("/api/owner/dashboard");
  currentUser = data.user;
  listings = data.products || [];
  showDashboard();
  await loadMarkets();
  if (new URLSearchParams(window.location.search).get("add") === "1") openEditor();
}

async function loadMarkets() {
  try {
    markets = await api("/api/markets");
  } catch (error) {
    markets = [];
  }
  const select = document.querySelector("#dashboard-market");
  select.replaceChildren(new Option("Independent shop", ""));
  markets.forEach((market) => {
    select.append(new Option(market.name, String(market.id)));
  });
  if (currentUser && currentUser.profile && currentUser.profile.market_id != null) {
    select.value = String(currentUser.profile.market_id);
  }
}

function openEditor(item = null) {
  const config = directoryConfig();
  const profile = currentUser.profile;
  document.querySelector("#editor-product-id").value = item ? String(item.id) : "";
  document.querySelector("#editor-kicker").textContent = config.kicker;
  document.querySelector("#editor-heading").textContent = item ? config.edit : config.add;
  document.querySelector("#editor-name-label").textContent = config.nameLabel;
  document.querySelector("#editor-image-label").textContent = config.photoLabel;
  document.querySelector("#editor-usage").textContent =
    `${formatStorage(profile.storage_used_bytes)} of ${formatStorage(profile.storage_limit_bytes)} used · ${planLabel(profile.plan)} plan`;
  document.querySelector("#editor-name").value = item ? item.name : "";
  document.querySelector("#editor-price").value = item ? String(item.price) : "";
  document.querySelector("#editor-price").min = profile.directory === "school" ? "0" : "1";
  fillCategories(item ? item.category : config.categories[0]);
  document.querySelector("#editor-submit").innerHTML = `${item ? "Save changes" : "Save listing"} <span>→</span>`;
  document.querySelector("#editor-upgrade").hidden = true;
  imageInput.value = "";
  imageInput.required = !item;
  resetPreview();
  const currentPhotos = document.querySelector("#current-photos");
  const currentRow = document.querySelector("#current-photo-row");
  if (item && item.images && item.images.length) {
    currentPhotos.hidden = false;
    currentRow.replaceChildren(...item.images.map((src) => {
      const image = document.createElement("img");
      image.src = src;
      image.alt = "";
      return image;
    }));
  } else {
    currentPhotos.hidden = true;
    currentRow.replaceChildren();
  }
  editor.showModal();
}

function openDelete(item) {
  pendingDeleteId = item.id;
  document.querySelector("#delete-copy").textContent =
    `${item.name} and its photos will leave the public marketplace.`;
  deleteDialog.showModal();
}

document.querySelector("#dashboard-login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const result = await api("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    if (result.user.role === "admin") {
      window.location.assign("/admin.html");
      return;
    }
    form.reset();
    await loadMarkets();
    await loadDashboard();
  } catch (error) {
    toast(error.message);
  }
});

document.querySelector("#dashboard-logout").addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
    currentUser = null;
    listings = [];
    showGate();
    toast("You have signed out.");
  } catch (error) {
    toast(error.message);
  }
});

document.querySelector("#add-listing-button").addEventListener("click", () => openEditor());
document.querySelector("#listing-search").addEventListener("input", renderListings);
document.querySelector("#close-editor").addEventListener("click", () => editor.close());
document.querySelector("#close-delete").addEventListener("click", () => deleteDialog.close());
document.querySelector("#cancel-delete").addEventListener("click", () => deleteDialog.close());
editor.addEventListener("click", (event) => {
  if (event.target === editor) editor.close();
});
deleteDialog.addEventListener("click", (event) => {
  if (event.target === deleteDialog) deleteDialog.close();
});

imageInput.addEventListener("change", () => {
  const files = Array.from(imageInput.files || []);
  if (!files.length) {
    resetPreview();
    return;
  }
  if (files.length > 3) {
    imageInput.value = "";
    resetPreview();
    toast("Choose no more than 3 photos per listing.");
    return;
  }
  if (files.some((file) => !["image/png", "image/jpeg", "image/webp"].includes(file.type))) {
    imageInput.value = "";
    resetPreview();
    toast("Choose PNG, JPEG, or WebP photos.");
    return;
  }
  if (files.some((file) => file.size > MAX_SOURCE_IMAGE_BYTES)) {
    imageInput.value = "";
    resetPreview();
    toast("Each original photo must be 20 MB or smaller.");
    return;
  }
  resetPreview();
  previewList.hidden = false;
  files.forEach((file) => {
    const url = URL.createObjectURL(file);
    previewUrls.push(url);
    const preview = document.createElement("img");
    preview.src = url;
    preview.alt = "";
    previewList.append(preview);
  });
  uploadLabel.innerHTML = `<strong>${files.length} photo${files.length === 1 ? "" : "s"} selected</strong><small>Compressed to about 100 KB each</small>`;
});

document.querySelector("#listing-editor-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const productId = document.querySelector("#editor-product-id").value;
  const selectedFiles = Array.from(imageInput.files || []);
  if (!productId && !selectedFiles.length) {
    toast("Choose 1–3 photos for a new listing.");
    return;
  }
  const submitButton = document.querySelector("#editor-submit");
  submitButton.disabled = true;
  submitButton.textContent = selectedFiles.length ? "Compressing photos…" : "Saving listing…";
  try {
    const formData = new FormData(form);
    formData.delete("productImage");
    for (let index = 0; index < selectedFiles.length; index += 1) {
      const compressed = await compressProductImage(selectedFiles[index]);
      const extension = compressed.type === "image/webp" ? "webp"
        : compressed.type === "image/png" ? "png" : "jpg";
      formData.append("productImage", compressed, `listing-photo-${index + 1}.${extension}`);
    }
    submitButton.textContent = "Saving listing…";
    const result = await api(productId ? `/api/products/${productId}` : "/api/products", {
      method: "POST",
      body: formData,
    });
    currentUser.profile.storage_used_bytes = result.storage_used_bytes;
    if (productId) {
      listings = listings.map((item) => (item.id === result.id ? result : item));
      toast("Listing updated.");
    } else {
      listings.unshift(result);
      toast("Listing added to your profile.");
    }
    editor.close();
    form.reset();
    resetPreview();
    renderStats();
    renderListings();
  } catch (error) {
    if (error.code === "storage_limit_reached") {
      const prompt = document.querySelector("#editor-upgrade");
      prompt.textContent =
        `This profile has used ${formatStorage(error.used_bytes)} of ${formatStorage(error.limit_bytes)}. Ask the administrator to upgrade the plan.`;
      prompt.hidden = false;
    } else {
      toast(error.message);
    }
  } finally {
    submitButton.disabled = false;
    submitButton.innerHTML = `${productId ? "Save changes" : "Save listing"} <span>→</span>`;
  }
});

document.querySelector("#confirm-delete").addEventListener("click", async () => {
  if (!pendingDeleteId) return;
  const button = document.querySelector("#confirm-delete");
  button.disabled = true;
  try {
    const result = await api(`/api/products/${pendingDeleteId}`, { method: "DELETE" });
    listings = listings.filter((item) => item.id !== pendingDeleteId);
    currentUser.profile.storage_used_bytes = result.storage_used_bytes;
    currentUser.profile.product_count = result.product_count;
    pendingDeleteId = null;
    deleteDialog.close();
    renderStats();
    renderListings();
    toast("Listing deleted.");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#dashboard-market-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const result = await api("/api/profile/market", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ market_id: document.querySelector("#dashboard-market").value || null }),
    });
    currentUser = result.user;
    renderStats();
    toast("Shop market connection updated.");
  } catch (error) {
    toast(error.message);
  }
});

loadDashboard().catch((error) => {
  showGate();
  toast(error.message);
});
