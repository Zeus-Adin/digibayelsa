let adminUser = null;
let accounts = [];
let selectedId = null;
let activeFilter = "pending";
let toastTimer;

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

function directoryLabel(directory) {
  return { shop: "Shop", hotel: "Hotel", fast_food: "Fast food", school: "School" }[directory] || directory || "Admin";
}

function statusLabel(status) {
  return {
    pending: "Pending approval",
    approved: "Approved",
    suspended: "Suspended",
    inactive: "Inactive",
    admin: "Admin",
  }[status] || status;
}

function matchingAccounts() {
  const query = document.querySelector("#account-search").value.trim().toLocaleLowerCase();
  return accounts.filter((account) => {
    const matchesFilter = activeFilter === "all" || account.status === activeFilter;
    const haystack = `${account.username} ${account.business_name} ${account.email} ${account.phone} ${account.directory}`.toLocaleLowerCase();
    return matchesFilter && (!query || haystack.includes(query));
  });
}

function renderStats() {
  const business = accounts.filter((account) => account.role === "business");
  document.querySelector("#stat-accounts").textContent = String(accounts.length);
  document.querySelector("#stat-pending").textContent = String(business.filter((account) => account.status === "pending").length);
  document.querySelector("#stat-approved").textContent = String(business.filter((account) => account.status === "approved").length);
  document.querySelector("#stat-suspended").textContent = String(business.filter((account) => account.status === "suspended").length);
  document.querySelector("#pending-count").textContent = String(business.filter((account) => account.status === "pending").length);
}

function renderAccounts() {
  const visible = matchingAccounts();
  document.querySelector("#account-count").textContent = String(visible.length);
  document.querySelector("#empty-accounts").hidden = visible.length > 0;
  document.querySelector("#account-list").replaceChildren(...visible.map((account) => {
    const card = document.createElement("button");
    card.className = `account-card${account.id === selectedId ? " selected" : ""}`;
    card.type = "button";
    const title = document.createElement("strong");
    title.textContent = account.business_name || account.username;
    const meta = document.createElement("span");
    meta.textContent = `@${account.username} · ${directoryLabel(account.directory || account.role)}`;
    const contact = document.createElement("span");
    contact.textContent = [account.phone, account.email].filter(Boolean).join(" · ") || "No contact details";
    const status = document.createElement("em");
    status.className = `account-status ${account.status}`;
    status.textContent = statusLabel(account.status);
    card.append(title, meta, contact, status);
    card.addEventListener("click", () => selectAccount(account.id));
    return card;
  }));
}

function selectAccount(accountId) {
  selectedId = accountId;
  const account = accounts.find((item) => item.id === accountId);
  renderAccounts();
  const form = document.querySelector("#account-form");
  if (!account) {
    form.hidden = true;
    return;
  }
  form.hidden = false;
  document.querySelector("#editor-title").textContent = account.business_name || account.username;
  document.querySelector("#editor-lead").textContent =
    `${statusLabel(account.status)} · ${directoryLabel(account.directory || account.role)} · ${account.product_count} listing${account.product_count === 1 ? "" : "s"}`;
  document.querySelector("#account-id").value = String(account.id);
  document.querySelector("#account-username").value = account.username;
  document.querySelector("#account-business").value = account.business_name || "";
  document.querySelector("#account-email").value = account.email || "";
  document.querySelector("#account-phone").value = account.phone || "";
  document.querySelector("#account-plan").value = account.plan || "Basic";
  document.querySelector("#account-password").value = "";
  document.querySelector("#account-approved").checked = Boolean(account.approved);
  document.querySelector("#account-active").checked = Boolean(account.account_active);
  document.querySelector("#profile-active").checked = Boolean(account.profile_active);
  document.querySelector("#account-suspended").checked = Boolean(account.suspended);
  document.querySelector("#account-verified").checked = Boolean(account.verified);
  document.querySelector("#email-verified").checked = Boolean(account.email_verified);
  const business = account.role === "business";
  document.querySelector("#business-fields").hidden = !business;
  document.querySelector("#account-toggles").hidden = !business;
  document.querySelector("#approve-account").hidden = !business || account.approved;
  document.querySelector("#account-business").required = business;
  document.querySelector("#account-email").required = business;
  document.querySelector("#account-phone").required = business;
}

function accountPayload() {
  const account = accounts.find((item) => item.id === selectedId);
  const payload = {
    username: document.querySelector("#account-username").value.trim(),
    new_password: document.querySelector("#account-password").value,
    account_active: document.querySelector("#account-active").checked,
  };
  if (account && account.role === "business") {
    Object.assign(payload, {
      business_name: document.querySelector("#account-business").value.trim(),
      email: document.querySelector("#account-email").value.trim(),
      phone: document.querySelector("#account-phone").value.trim(),
      plan: document.querySelector("#account-plan").value,
      approved: document.querySelector("#account-approved").checked,
      profile_active: document.querySelector("#profile-active").checked,
      suspended: document.querySelector("#account-suspended").checked,
      verified: document.querySelector("#account-verified").checked,
      email_verified: document.querySelector("#email-verified").checked,
    });
  }
  return payload;
}

async function loadAccounts(keepSelection = true) {
  accounts = await api("/api/admin/accounts");
  renderStats();
  if (!keepSelection || !accounts.some((account) => account.id === selectedId)) {
    const pending = accounts.find((account) => account.status === "pending");
    selectedId = pending ? pending.id : (accounts[0] ? accounts[0].id : null);
  }
  renderAccounts();
  if (selectedId) selectAccount(selectedId);
}

async function startPage() {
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
    await loadAccounts(false);
  } catch (error) {
    toast(error.message);
    window.setTimeout(() => window.location.replace("/"), 900);
  }
}

document.querySelector("#account-search").addEventListener("input", renderAccounts);
document.querySelectorAll(".account-filters .category-chip").forEach((button) => {
  button.classList.toggle("selected", button.dataset.filter === activeFilter);
  button.addEventListener("click", () => {
    activeFilter = button.dataset.filter;
    document.querySelectorAll(".account-filters .category-chip").forEach((chip) => {
      chip.classList.toggle("selected", chip === button);
    });
    renderAccounts();
  });
});

document.querySelector("#account-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedId) return;
  const submit = event.currentTarget.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    await api(`/api/admin/accounts/${selectedId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(accountPayload()),
    });
    toast("Account updated.");
    await loadAccounts();
  } catch (error) {
    toast(error.message);
  } finally {
    submit.disabled = false;
  }
});

document.querySelector("#approve-account").addEventListener("click", async () => {
  if (!selectedId) return;
  const button = document.querySelector("#approve-account");
  button.disabled = true;
  try {
    await api(`/api/admin/accounts/${selectedId}/approve`, { method: "POST" });
    toast("Account approved. The profile can now appear on the marketplace.");
    activeFilter = "all";
    document.querySelectorAll(".account-filters .category-chip").forEach((chip) => {
      chip.classList.toggle("selected", chip.dataset.filter === "all");
    });
    await loadAccounts();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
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
    await loadAccounts(false);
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

startPage();
