document.querySelectorAll("[data-password-toggle]").forEach((button) => {
    button.addEventListener("click", () => {
        const input = button.parentElement.querySelector("input");

        if (!input) {
            return;
        }

        const shouldShow = input.type === "password";
        input.type = shouldShow ? "text" : "password";
        button.setAttribute("aria-label", shouldShow ? "Hide password" : "Show password");
    });
});

document.querySelectorAll("[data-bs-toggle='collapse']").forEach((button) => {
    button.addEventListener("click", () => {
        const target = document.querySelector(button.getAttribute("data-bs-target"));

        if (!target) {
            return;
        }

        const isOpen = target.classList.toggle("show");
        button.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });
});

document.querySelectorAll("[data-notification-popup]").forEach((popup) => {
    const notificationId = popup.getAttribute("data-notification-id");
    const storageKey = "yuraisha:last-notification-popup";

    function rememberNotification() {
        try {
            localStorage.setItem(storageKey, notificationId);
        } catch (error) {
            return;
        }
    }

    function hidePopup() {
        popup.classList.remove("is-visible");
        window.setTimeout(() => {
            popup.hidden = true;
        }, 220);
    }

    let lastSeenId = null;
    try {
        lastSeenId = localStorage.getItem(storageKey);
    } catch (error) {
        lastSeenId = null;
    }

    if (!notificationId || notificationId === lastSeenId) {
        return;
    }

    popup.hidden = false;
    window.requestAnimationFrame(() => {
        popup.classList.add("is-visible");
    });
    rememberNotification();

    const dismissButton = popup.querySelector("[data-notification-dismiss]");
    if (dismissButton) {
        dismissButton.addEventListener("click", hidePopup);
    }

    const viewLink = popup.querySelector("[data-notification-view]");
    if (viewLink) {
        viewLink.addEventListener("click", rememberNotification);
    }
});


async function loadCpoPrice(forceRefresh = false) {
    const pill = document.getElementById("cpoTickerPill");
    if (!pill) return;
    const priceEl = document.getElementById("cpoTickerPrice");
    const subEl = document.getElementById("cpoTickerSub");
    const dotEl = document.getElementById("cpoPulseDot");
    const btn = document.getElementById("cpoTickerRefreshBtn");
    const cardPriceEl = document.getElementById("cpoCardPrice");
    const cardChangeEl = document.getElementById("cpoCardChange");
    const cardRefEl = document.getElementById("cpoCardRefDate");
    const cardStatusEl = document.getElementById("cpoCardStatusBadge");
    const cardBtn = document.getElementById("cpoCardRefreshBtn");

    if (btn) btn.disabled = true;
    if (cardBtn) {
        cardBtn.disabled = true;
        cardBtn.textContent = "Refreshing...";
    }
    try {
        const res = await fetch("/api/cpo-price" + (forceRefresh ? "?force=1" : ""));
        const data = await res.json();

        if (priceEl) {
            priceEl.textContent = data.price_formatted ? `CPO: ${data.price_formatted}/t` : "CPO: Unavailable";
        }
        if (subEl) {
            const shortDate = (data.reference_date || "-").replace(/\s+20[0-9]{2}$/, "");
            const changeVal = data.change_rm_formatted ? data.change_rm_formatted.replace("RM ", "") : "0.00";
            subEl.textContent = `(${changeVal} \u2022 ${shortDate})`;
            subEl.classList.remove("is-up", "is-down");
            if (data.trend === "up") subEl.classList.add("is-up");
            else if (data.trend === "down") subEl.classList.add("is-down");
        }
        if (dotEl) {
            dotEl.classList.remove("is-cached", "is-unavailable");
            if (data.status === "cached") dotEl.classList.add("is-cached");
            else if (data.status !== "live") dotEl.classList.add("is-unavailable");
        }
        pill.title = `MPOB Daily Crude Palm Oil Price (RM/Tonne) \u2022 Reference Date: ${data.reference_date || "-"} \u2022 Source: MPOB`;

        if (cardPriceEl) {
            cardPriceEl.innerHTML = `${data.price_formatted || "Unavailable"} <span class="fw-normal text-muted" style="font-size: 12px;">/ Tonne</span>`;
        }
        if (cardRefEl) {
            cardRefEl.textContent = `Reference Date: ${data.reference_date || "-"}`;
        }
        if (cardStatusEl) {
            cardStatusEl.textContent = (data.status_label || "LIVE \u2022 MPOB").toUpperCase();
            cardStatusEl.className = "badge rounded-pill " + (
                data.status === "live"
                    ? "bg-success-subtle text-success border border-success-subtle"
                    : (data.status === "cached"
                        ? "bg-warning-subtle text-warning-emphasis border border-warning-subtle"
                        : "bg-secondary-subtle text-secondary")
            );
        }
        if (cardChangeEl) {
            cardChangeEl.textContent = `${data.change_rm_formatted || "RM 0.00"} / ${data.change_pct_formatted || "0.00%"}`;
            cardChangeEl.className = "badge " + (
                data.trend === "up"
                    ? "bg-success-subtle text-success border border-success-subtle"
                    : (data.trend === "down"
                        ? "bg-danger-subtle text-danger border border-danger-subtle"
                        : "bg-secondary-subtle text-secondary")
            );
        }
    } catch (err) {
        if (priceEl) priceEl.textContent = "CPO: Unavailable";
        if (dotEl) {
            dotEl.classList.remove("is-cached");
            dotEl.classList.add("is-unavailable");
        }
    } finally {
        if (btn) btn.disabled = false;
        if (cardBtn) {
            cardBtn.disabled = false;
            cardBtn.textContent = "Refresh Now";
        }
    }
}

document.addEventListener("DOMContentLoaded", function () {
    if (document.getElementById("cpoTickerPill")) {
        loadCpoPrice(false);
        setInterval(function () { loadCpoPrice(false); }, 15 * 60 * 1000);
    }
});
