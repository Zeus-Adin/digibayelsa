let adminUser = null;
let adminMarkets = [];
let adminStreets = [];
let adminProfiles = [];
let adminAdverts = [];
let matchingProfiles = [];
let profilePage = 0;
const selectedProfileIds = new Set();
let toastTimer;
let bulkPlanPending = false;

async function api(url, options) {
  const response = await fetch(url, options);
  let result;
  try {
    result = await response.json();
  } catch (error) {
    throw new Error("The marketplace could not be reached. Please try again.");
  }
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
  return result;
}

function toast(message) {
  const element = document.querySelector("#toast");
  element.textContent = message;
  element.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => element.classList.remove("show"), 3200);
}

function makeOption(value, label) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  return option;
}

function formatStorage(bytes) {
  const size = Number(bytes) || 0;
  return size < 1024 * 1024
    ? `${Math.round(size / 1024)} KB`
    : `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function renderMarkets() {
  document.querySelector("#market-count").textContent = String(adminMarkets.length);
  const marketList = document.querySelector("#market-list");
  marketList.replaceChildren(...adminMarkets.map((market) => {
    const item = document.createElement("div");
    item.className = "location-item";
    const title = document.createElement("strong");
    title.textContent = market.name;
    const meta = document.createElement("small");
    meta.textContent = `${market.street_count} streets · ${market.business_count} shops`;
    item.append(title, meta);
    return item;
  }));
  const streetMarket = document.querySelector("#street-market");
  const currentValue = streetMarket.value;
  streetMarket.replaceChildren(makeOption("", "Choose a market"));
  adminMarkets.forEach((market) => streetMarket.append(makeOption(String(market.id), market.name)));
  if (adminMarkets.some((market) => String(market.id) === currentValue)) streetMarket.value = currentValue;
}

function renderStreets() {
  document.querySelector("#street-count").textContent = String(adminStreets.length);
  const streetList = document.querySelector("#street-list");
  streetList.replaceChildren(...adminStreets.map((street) => {
    const item = document.createElement("div");
    item.className = "location-item";
    const title = document.createElement("strong");
    title.textContent = street.name;
    const meta = document.createElement("small");
    meta.textContent = `${street.market_name} · ${street.business_count} shops`;
    item.append(title, meta);
    return item;
  }));
}

function updateProfileControls() {
  const visibleCards = Array.from(document.querySelectorAll(".profile-card"));
  const visibleIds = visibleCards.map((card) => Number(card.dataset.profileId));
  const selectedVisible = visibleIds.filter((id) => selectedProfileIds.has(id)).length;
  const selectVisible = document.querySelector("#select-visible-profiles");
  selectVisible.checked = visibleIds.length > 0 && selectedVisible === visibleIds.length;
  selectVisible.indeterminate = selectedVisible > 0 && selectedVisible < visibleIds.length;

  const matchingSelected = matchingProfiles.filter((profile) =>
    selectedProfileIds.has(profile.id)
  ).length;
  document.querySelector("#profile-results").textContent =
    `Profile ${matchingProfiles.length ? profilePage + 1 : 0} of ${matchingProfiles.length} matches · ${selectedProfileIds.size} selected`;
  const selectMatching = document.querySelector("#select-matching-profiles");
  selectMatching.disabled = matchingProfiles.length === 0;
  selectMatching.textContent = matchingProfiles.length > 0
    && matchingSelected === matchingProfiles.length
    ? `Clear selection of ${matchingProfiles.length} matching businesses`
    : `Select all ${matchingProfiles.length} matching businesses`;

  const submit = document.querySelector("#bulk-plan-submit");
  submit.disabled = selectedProfileIds.size === 0 || bulkPlanPending;
  submit.textContent = `Apply plan to selected (${selectedProfileIds.size})`;
}

function renderProfiles() {
  const query = document.querySelector("#profile-search").value.trim().toLocaleLowerCase();
  matchingProfiles = adminProfiles.filter((profile) => [
    profile.business_name,
    profile.username,
    profile.market_name,
    profile.street_name,
    profile.directory,
    profile.email,
    profile.phone,
  ].filter(Boolean).join(" ").toLocaleLowerCase().includes(query));
  profilePage = Math.min(profilePage, Math.max(0, matchingProfiles.length - 1));
  const pageProfile = matchingProfiles[profilePage];
  const list = document.querySelector("#profile-list");
  list.replaceChildren(...(pageProfile ? [profileCard(pageProfile)] : []));
  document.querySelector("#empty-profiles").hidden = adminProfiles.length > 0;
  document.querySelector("#no-profile-results").hidden =
    adminProfiles.length === 0 || matchingProfiles.length > 0;
  document.querySelector("#profile-page-label").textContent =
    `Profile ${matchingProfiles.length ? profilePage + 1 : 0} of ${matchingProfiles.length}`;
  document.querySelector("#profile-previous").disabled = profilePage === 0;
  document.querySelector("#profile-next").disabled =
    matchingProfiles.length === 0 || profilePage >= matchingProfiles.length - 1;
  updateProfileControls();
}

function profileCard(profile) {
  const card = document.createElement("article");
  card.className = "profile-card";
  card.dataset.profileId = String(profile.id);
  const heading = document.createElement("div");
  heading.className = "profile-card-heading";
  const profileIdentity = document.createElement("div");
  profileIdentity.className = "profile-identity";
  const selectLabel = document.createElement("label");
  selectLabel.className = "profile-select";
  const selectInput = document.createElement("input");
  selectInput.type = "checkbox";
  selectInput.checked = selectedProfileIds.has(profile.id);
  selectInput.setAttribute("aria-label", `Select ${profile.business_name} for a bulk plan change`);
  selectInput.addEventListener("change", () => {
    if (selectInput.checked) selectedProfileIds.add(profile.id);
    else selectedProfileIds.delete(profile.id);
    updateProfileControls();
  });
  selectLabel.append(selectInput);
  const identity = document.createElement("div");
  const title = document.createElement("h3");
  title.textContent = profile.business_name;
  const username = document.createElement("p");
  username.textContent = `@${profile.username} · ${{ shop: "Shop", hotel: "Hotel", fast_food: "Fast food", school: "School" }[profile.directory] || "Shop"}`;
  const contact = document.createElement("p");
  contact.textContent = [profile.phone, profile.email, profile.approved === false ? "Pending approval" : (profile.verified ? "Verified" : "Awaiting verification")].filter(Boolean).join(" · ");
  identity.append(title, username, contact);
  profileIdentity.append(selectLabel, identity);
  const count = document.createElement("span");
  count.className = "profile-uploads";
  const storageUsed = Number(profile.storage_used_bytes) || 0;
  const storageLimit = Number(profile.storage_limit_bytes) || 0;
  const storageFull = storageLimit > 0 && storageUsed >= storageLimit;
  count.classList.toggle("storage-full", storageFull);
  count.textContent = `${formatStorage(storageUsed)} / ${formatStorage(storageLimit)}`;
  heading.append(profileIdentity, count);

  const storageMeter = document.createElement("div");
  storageMeter.className = "profile-storage-meter";
  const storageLabel = document.createElement("small");
  storageLabel.textContent = storageFull
    ? "Photo storage full — upgrade this shop's plan"
    : "Photo storage used";
  const progress = document.createElement("progress");
  progress.max = storageLimit || 1;
  progress.value = Math.min(storageUsed, storageLimit || 1);
  progress.setAttribute(
    "aria-label",
    `${formatStorage(storageUsed)} of ${formatStorage(storageLimit)} photo storage used`
  );
  if (storageFull) progress.classList.add("storage-full");
  storageMeter.append(storageLabel, progress);

  const settings = document.createElement("div");
  settings.className = "profile-settings";
  const marketField = document.createElement("label");
  marketField.className = "profile-field";
  marketField.append(document.createTextNode("Market"));
  const marketSelect = document.createElement("select");
  marketSelect.className = "form-input profile-market";
  marketSelect.append(makeOption("", "Independent shop"));
  adminMarkets.forEach((market) => marketSelect.append(makeOption(String(market.id), market.name)));
  marketSelect.value = profile.market_id == null ? "" : String(profile.market_id);
  marketField.append(marketSelect);

  const streetField = document.createElement("label");
  streetField.className = "profile-field";
  streetField.append(document.createTextNode("Street"));
  const streetSelect = document.createElement("select");
  streetSelect.className = "form-input profile-street";
  streetField.append(streetSelect);

  const planField = document.createElement("label");
  planField.className = "profile-field";
  planField.append(document.createTextNode("Profile plan"));
  const planSelect = document.createElement("select");
  planSelect.className = "form-input profile-plan";
  [
    ["Basic", "Basic · 5 MB"],
    ["Pro", "Professional · 20 MB"],
    ["Business", "Business / Premium · 100 MB"],
  ].forEach(([plan, label]) => planSelect.append(makeOption(plan, label)));
  planSelect.value = profile.plan;
  planField.append(planSelect);

  function updateStreets() {
    const marketId = marketSelect.value;
    const validStreets = adminStreets.filter((street) => String(street.market_id) === marketId);
    streetSelect.replaceChildren(makeOption("", marketId ? "No street assigned" : "Choose a market first"));
    validStreets.forEach((street) => streetSelect.append(makeOption(String(street.id), street.name)));
    if (validStreets.some((street) => String(street.id) === String(profile.street_id))) {
      streetSelect.value = String(profile.street_id);
    }
  }
  marketSelect.addEventListener("change", updateStreets);
  updateStreets();
  const isShop = (profile.directory || "shop") === "shop";
  marketField.hidden = !isShop;
  streetField.hidden = !isShop;

  settings.append(marketField, streetField, planField);
  const toggles = document.createElement("div");
  toggles.className = "profile-toggles";
  const toggleFields = [
    ["profile_active", "Profile active", Boolean(profile.profile_active)],
    ["account_active", "Account active", Boolean(profile.account_active)],
    ["suspended", "Suspended", Boolean(profile.suspended)],
    ["verified", "Verified", Boolean(profile.verified)],
  ];
  toggleFields.forEach(([field, label, checked]) => {
    const toggle = document.createElement("label");
    toggle.className = "status-toggle";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = field;
    checkbox.checked = checked;
    toggle.append(checkbox, document.createTextNode(label));
    toggles.append(toggle);
  });

  const footer = document.createElement("div");
  footer.className = "profile-card-footer";
  const status = document.createElement("span");
  status.className = `profile-state ${profile.suspended ? "state-suspended" : profile.profile_active && profile.account_active ? "state-active" : "state-inactive"}`;
  status.textContent = profile.suspended ? "Suspended" : profile.profile_active && profile.account_active ? "Active" : "Inactive";
  const save = document.createElement("button");
  save.className = "primary-button";
  save.type = "button";
  save.textContent = "Save profile";
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      await api(`/api/admin/profiles/${profile.id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          market_id: isShop ? (marketSelect.value || null) : null,
          street_id: isShop ? (streetSelect.value || null) : null,
          plan: planSelect.value,
          profile_active: card.querySelector(".profile_active").checked,
          account_active: card.querySelector(".account_active").checked,
          suspended: card.querySelector(".suspended").checked,
          verified: card.querySelector(".verified").checked,
        }),
      });
      toast(`Saved ${profile.business_name}'s profile settings.`);
      await loadDashboard();
    } catch (error) {
      toast(error.message);
    } finally {
      save.disabled = false;
    }
  });
  footer.append(status, save);
  card.append(heading, storageMeter, settings, toggles, footer);
  return card;
}

function formatAdvertTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function renderAdverts() {
  document.querySelector("#advert-count").textContent = String(adminAdverts.length);
  const list = document.querySelector("#advert-admin-list");
  document.querySelector("#empty-adverts").hidden = adminAdverts.length > 0;
  list.replaceChildren(...adminAdverts.map((advert) => {
    const card = document.createElement("article");
    card.className = "advert-admin-card";
    const image = document.createElement("img");
    image.src = advert.image;
    image.alt = `${advert.business_name} banner`;
    const copy = document.createElement("div");
    copy.className = "advert-admin-copy";
    const title = document.createElement("h3");
    title.textContent = advert.business_name;
    const caption = document.createElement("p");
    caption.textContent = advert.caption;
    const status = document.createElement("span");
    status.className = `advert-status ${advert.status}`;
    status.textContent = advert.status;
    const meta = document.createElement("div");
    meta.className = "advert-admin-meta";
    const period = advert.billing_period === "weekly" ? "week" : "day";
    const paid = advert.amount_paid == null ? "Amount not recorded" : `₦${Number(advert.amount_paid).toLocaleString("en-NG")} paid`;
    meta.textContent = `${advert.duration_units} ${period}${advert.duration_units === 1 ? "" : "s"} · ${paid} · ${formatAdvertTime(advert.starts_at)} to ${formatAdvertTime(advert.ends_at)}`;
    const actions = document.createElement("div");
    actions.className = "advert-admin-actions";
    const toggle = document.createElement("button");
    toggle.className = "ghost-button";
    toggle.type = "button";
    toggle.textContent = advert.is_active ? "Pause advert" : "Resume advert";
    toggle.addEventListener("click", async () => {
      toggle.disabled = true;
      try {
        await api(`/api/admin/adverts/${advert.id}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_active: !advert.is_active }),
        });
        toast(advert.is_active ? "Advert paused." : "Advert resumed.");
        await loadDashboard();
      } catch (error) {
        toast(error.message);
      } finally {
        toggle.disabled = false;
      }
    });
    const remove = document.createElement("button");
    remove.className = "text-button";
    remove.type = "button";
    remove.textContent = "Delete";
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      try {
        await api(`/api/admin/adverts/${advert.id}`, { method: "DELETE" });
        toast("Advert deleted.");
        await loadDashboard();
      } catch (error) {
        toast(error.message);
      } finally {
        remove.disabled = false;
      }
    });
    actions.append(toggle, remove);
    copy.append(title, caption, status, meta, actions);
    card.append(image, copy);
    return card;
  }));
}

async function loadDashboard() {
  const [summary, markets, streets, profiles, adverts] = await Promise.all([
    api("/api/admin/summary"),
    api("/api/admin/markets"),
    api("/api/admin/streets"),
    api("/api/admin/profiles"),
    api("/api/admin/adverts"),
  ]);
  adminMarkets = markets;
  adminStreets = streets;
  adminProfiles = profiles;
  adminAdverts = adverts;
  const existingProfileIds = new Set(profiles.map((profile) => profile.id));
  for (const profileId of selectedProfileIds) {
    if (!existingProfileIds.has(profileId)) selectedProfileIds.delete(profileId);
  }
  document.querySelector("#stat-businesses").textContent = String(summary.businesses);
  document.querySelector("#stat-pending").textContent = String(summary.pending || 0);
  document.querySelector("#stat-active").textContent = String(summary.active);
  document.querySelector("#stat-suspended").textContent = String(summary.suspended);
  document.querySelector("#profile-count").textContent = String(profiles.length);
  renderMarkets();
  renderStreets();
  renderProfiles();
  renderAdverts();
}

document.querySelector("#profile-search").addEventListener("input", () => {
  profilePage = 0;
  renderProfiles();
});

document.querySelector("#select-visible-profiles").addEventListener("change", (event) => {
  const visibleCards = Array.from(document.querySelectorAll(".profile-card"));
  visibleCards.forEach((card) => {
    const profileId = Number(card.dataset.profileId);
    if (event.currentTarget.checked) selectedProfileIds.add(profileId);
    else selectedProfileIds.delete(profileId);
    card.querySelector(".profile-select input").checked = event.currentTarget.checked;
  });
  updateProfileControls();
});

document.querySelector("#select-matching-profiles").addEventListener("click", () => {
  const allMatchingSelected = matchingProfiles.length > 0
    && matchingProfiles.every((profile) => selectedProfileIds.has(profile.id));
  matchingProfiles.forEach((profile) => {
    if (allMatchingSelected) selectedProfileIds.delete(profile.id);
    else selectedProfileIds.add(profile.id);
  });
  const currentCard = document.querySelector(".profile-card");
  if (currentCard) {
    const profileId = Number(currentCard.dataset.profileId);
    currentCard.querySelector(".profile-select input").checked =
      selectedProfileIds.has(profileId);
  }
  updateProfileControls();
});

document.querySelector("#profile-previous").addEventListener("click", () => {
  if (profilePage > 0) {
    profilePage -= 1;
    renderProfiles();
  }
});

document.querySelector("#profile-next").addEventListener("click", () => {
  if (profilePage < matchingProfiles.length - 1) {
    profilePage += 1;
    renderProfiles();
  }
});

document.querySelector("#bulk-plan-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedProfileIds.size || bulkPlanPending) return;
  bulkPlanPending = true;
  updateProfileControls();
  try {
    const plan = document.querySelector("#bulk-plan").value;
    const result = await api("/api/admin/profiles/bulk-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        profile_ids: Array.from(selectedProfileIds),
        plan,
      }),
    });
    selectedProfileIds.clear();
    toast(`Updated ${result.updated} business plans.`);
    await loadDashboard();
  } catch (error) {
    toast(error.message);
  } finally {
    bulkPlanPending = false;
    updateProfileControls();
  }
});

const advertBilling = document.querySelector("#advert-billing");
const advertDuration = document.querySelector("#advert-duration");
const advertDurationLabel = document.querySelector("#advert-duration-label");
const advertImage = document.querySelector("#advert-image");
const advertPreview = document.querySelector("#advert-image-preview");
const advertUploadLabel = document.querySelector("#advert-upload-label");

function syncAdvertDuration() {
  const weekly = advertBilling.value === "weekly";
  advertDurationLabel.textContent = weekly ? "Number of weeks" : "Number of days";
  advertDuration.max = weekly ? "12" : "31";
  if (Number(advertDuration.value) > Number(advertDuration.max)) {
    advertDuration.value = advertDuration.max;
  }
}

advertBilling.addEventListener("change", syncAdvertDuration);
advertImage.addEventListener("change", () => {
  const file = advertImage.files && advertImage.files[0];
  if (!file) {
    advertPreview.hidden = true;
    advertPreview.removeAttribute("src");
    advertUploadLabel.innerHTML = "<strong>Choose a banner image</strong><small>PNG, JPG or WebP, up to 8 MB</small>";
    return;
  }
  advertPreview.src = URL.createObjectURL(file);
  advertPreview.hidden = false;
  advertUploadLabel.innerHTML = `<strong>${file.name}</strong><small>Ready to publish</small>`;
});

document.querySelector("#advert-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    const formData = new FormData(form);
    if (!formData.get("starts_at")) formData.delete("starts_at");
    if (!formData.get("amount_paid")) formData.delete("amount_paid");
    await api("/api/admin/adverts", { method: "POST", body: formData });
    form.reset();
    advertPreview.hidden = true;
    advertPreview.removeAttribute("src");
    advertUploadLabel.innerHTML = "<strong>Choose a banner image</strong><small>PNG, JPG or WebP, up to 8 MB</small>";
    syncAdvertDuration();
    toast("Homepage banner advert saved.");
    await loadDashboard();
  } catch (error) {
    toast(error.message);
  } finally {
    submit.disabled = false;
  }
});

document.querySelector("#market-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const input = form.elements.name;
  try {
    await api("/api/admin/markets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: input.value }),
    });
    form.reset();
    toast("Market created.");
    await loadDashboard();
  } catch (error) {
    toast(error.message);
  }
});

document.querySelector("#street-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    await api("/api/admin/streets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        market_id: form.elements.market_id.value,
        name: form.elements.name.value,
      }),
    });
    form.elements.name.value = "";
    toast("Street created.");
    await loadDashboard();
  } catch (error) {
    toast(error.message);
  }
});

document.querySelector("#password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    const result = await api("/api/auth/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    adminUser = result.user;
    form.reset();
    document.querySelector("#password-dialog").close();
    toast("Admin password updated.");
    await loadDashboard();
  } catch (error) {
    toast(error.message);
  } finally {
    submit.disabled = false;
  }
});

document.querySelector("#password-dialog").addEventListener("cancel", (event) => {
  if (adminUser && adminUser.must_change_password) event.preventDefault();
});

document.querySelector("#admin-logout").addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
    window.location.assign("/");
  } catch (error) {
    toast(error.message);
  }
});

document.querySelectorAll("[data-export]").forEach((button) => {
  button.addEventListener("click", async () => {
    const format = button.dataset.export;
    button.disabled = true;
    try {
      const response = await fetch(`/api/admin/export?format=${encodeURIComponent(format)}`);
      if (!response.ok) {
        const result = await response.json();
        throw new Error(result.error || `Export failed (${response.status}).`);
      }
      const blob = await response.blob();
      const extension = format === "csv" ? "csv.zip" : format === "postgresql" ? "postgresql.sql" : "json";
      const url = URL.createObjectURL(blob);
      const download = document.createElement("a");
      download.href = url;
      download.download = `digibayelsa-export.${extension}`;
      document.body.append(download);
      download.click();
      download.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast(`${format.toUpperCase()} export downloaded.`);
    } catch (error) {
      toast(error.message);
    } finally {
      button.disabled = false;
    }
  });
});

const resetForm = document.querySelector("#reset-form");
const resetConfirmation = document.querySelector("#reset-confirmation");
const resetButton = document.querySelector("#reset-submit");
resetConfirmation.addEventListener("input", () => {
  resetButton.disabled = resetConfirmation.value !== "RESET DIGIBAYELSA";
});
resetForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (resetConfirmation.value !== "RESET DIGIBAYELSA") return;
  resetButton.disabled = true;
  try {
    const result = await api("/api/admin/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirmation: resetConfirmation.value }),
    });
    resetForm.reset();
    toast(`Marketplace reset complete. Removed ${result.deleted.business_accounts} business accounts.`);
    await loadDashboard();
  } catch (error) {
    toast(error.message);
    resetButton.disabled = false;
  }
});

async function startDashboard() {
  try {
    const result = await api("/api/auth/me");
    adminUser = result.user;
    if (!adminUser || adminUser.role !== "admin") {
      window.location.replace("/");
      return;
    }
    document.querySelector("#admin-username").textContent = adminUser.username;
    if (adminUser.must_change_password) {
      document.querySelector("#password-dialog").showModal();
      return;
    }
    await loadDashboard();
  } catch (error) {
    toast(error.message);
    window.setTimeout(() => window.location.replace("/"), 900);
  }
}

startDashboard();
