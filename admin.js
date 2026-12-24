let adminUser = null;
let adminMarkets = [];
let adminStreets = [];
let adminProfiles = [];
let matchingProfiles = [];
let profilePage = 0;
const selectedProfileIds = new Set();
let toastTimer;
let bulkPlanPending = false;

async function api(url, options) {
  const response = await fetch(url, options);
  const result = await response.json();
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
  username.textContent = `@${profile.username}`;
  identity.append(title, username);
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

  settings.append(marketField, streetField, planField);
  const toggles = document.createElement("div");
  toggles.className = "profile-toggles";
  const toggleFields = [
    ["profile_active", "Profile active", Boolean(profile.profile_active)],
    ["account_active", "Account active", Boolean(profile.account_active)],
    ["suspended", "Suspended", Boolean(profile.suspended)],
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
          market_id: marketSelect.value || null,
          street_id: streetSelect.value || null,
          plan: planSelect.value,
          profile_active: card.querySelector(".profile_active").checked,
          account_active: card.querySelector(".account_active").checked,
          suspended: card.querySelector(".suspended").checked,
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

async function loadDashboard() {
  const [summary, markets, streets, profiles] = await Promise.all([
    api("/api/admin/summary"),
    api("/api/admin/markets"),
    api("/api/admin/streets"),
    api("/api/admin/profiles"),
  ]);
  adminMarkets = markets;
  adminStreets = streets;
  adminProfiles = profiles;
  const existingProfileIds = new Set(profiles.map((profile) => profile.id));
  for (const profileId of selectedProfileIds) {
    if (!existingProfileIds.has(profileId)) selectedProfileIds.delete(profileId);
  }
  document.querySelector("#stat-businesses").textContent = String(summary.businesses);
  document.querySelector("#stat-active").textContent = String(summary.active);
  document.querySelector("#stat-suspended").textContent = String(summary.suspended);
  document.querySelector("#stat-products").textContent = String(summary.products);
  document.querySelector("#profile-count").textContent = String(profiles.length);
  renderMarkets();
  renderStreets();
  renderProfiles();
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
