// CHECKOUT: place an order, send an M-Pesa prompt, then poll until confirmed.
// The customer stays on this page and watches the status update live.
(async function () {
    // no token = not logged in
    const token = localStorage.getItem('shamba_token');
    if (!token) { window.location.href = 'login.html'; return; }
    const authHeaders = { 'Authorization': `Bearer ${token}` };

    // product id comes from the URL: order.html?product=5
    const productId = new URLSearchParams(window.location.search).get('product');
    if (!productId) { window.location.href = 'products.html'; return; }

    // DOM references (grabbed once)
    const summary = document.getElementById('product-summary');
    const form = document.getElementById('checkout-form');
    const qtyInput = document.getElementById('order-qty');
    const qtyError = document.getElementById('qty-error');
    const totalEl = document.getElementById('order-total');
    const phoneInput = document.getElementById('phone');
    const locationInput = document.getElementById('location');
    const emailInput = document.getElementById('email');
    const btn = document.getElementById('pay-btn');
    const msg = document.getElementById('checkout-msg');

    // ---- State machine: only one of these is visible at a time ----
    const STATES = ['form', 'waiting', 'success', 'failed', 'timeout'];
    function showState(name) {
        STATES.forEach(s => {
            const el = document.getElementById('state-' + s);
            if (el) el.style.display = s === name ? '' : 'none';
        });
    }

    // Inline error under the form (used before submission and after checkout failure)
    function say(text, ok) {
        msg.textContent = text;
        msg.className = 'feedback ' + (ok ? 'success' : 'error');
    }

    // ---- Load product & current user ----
    let product, me;
    try {
        const [pRes, meRes] = await Promise.all([
            fetch(`${API_BASE}/api/products/${encodeURIComponent(productId)}`),
            fetch(`${API_BASE}/api/me`, { headers: authHeaders }),
        ]);
        if (meRes.status === 401) { clearSession(); window.location.href = 'login.html'; return; }
        if (!pRes.ok) {
            say('That product is no longer available. Taking you back to the shop...', false);
            setTimeout(() => { window.location.href = 'products.html'; }, 2000);
            return;
        }
        product = await pRes.json();
        me = await meRes.json();
    } catch {
        summary.textContent = 'Cannot connect to the backend. Is uvicorn running?';
        btn.disabled = true;
        return;
    }

    // Farmers can't buy
    if (me.role === 'farmer') {
        say("Farmers can't place orders. Log in with a customer account to buy.", false);
        btn.disabled = true;
        setTimeout(() => { window.location.href = 'dashboard.html'; }, 2500);
        return;
    }

    // Out of stock
    if (product.stock <= 0) {
        summary.textContent = `${product.item_name} is out of stock.`;
        btn.disabled = true;
        qtyInput.disabled = true;
        return;
    }

    // Fill summary and defaults
    summary.textContent = `${product.item_name} · ${formatKES(product.unit_price)} / ${product.unit} · by ${product.farmer_username || 'the farmer'}`;
    qtyInput.min = 1;
    qtyInput.max = product.stock;
    qtyInput.value = 1;
    document.getElementById('qty-unit').textContent = product.unit;
    document.getElementById('qty-hint').textContent = `${product.stock} ${product.unit} available`;
    phoneInput.value = me.phone || '';
    emailInput.value = me.email || '';

    // ---- Quantity validation + running total ----
    function currentQty() {
        const n = parseInt(qtyInput.value, 10);
        if (n > product.stock) {
            qtyError.textContent = `Only ${product.stock} ${product.unit} available in stock!`;
            qtyError.className = 'feedback error';
            qtyError.style.display = 'block';
            return null;
        }
        if (Number.isInteger(n) && n >= 1 && n <= product.stock) {
            qtyError.textContent = '';
            qtyError.style.display = 'none';
            return n;
        }
        return null;
    }
    function updateTotal() {
        const qty = currentQty();
        totalEl.textContent = qty ? formatKES(product.unit_price * qty) : '—';
    }
    qtyInput.addEventListener('input', updateTotal);
    updateTotal();

    // ---- Poll /verify until the order is paid, failed, or we give up ----
    // Returns: { ok, order } | { failed: true } | { timeout: true } | { unauth: true }
    async function pollForPayment(orderId, maxAttempts = 25, intervalMs = 3000, onTick = null) {
        for (let i = 1; i <= maxAttempts; i++) {
            await pause(intervalMs);
            if (onTick) onTick(i, maxAttempts);
            try {
                const res = await fetch(`${API_BASE}/api/orders/${orderId}/verify`, {
                    method: 'POST', headers: authHeaders,
                });
                // token expired mid-flow: bail out so the user re-authenticates
                if (res.status === 401) return { unauth: true };
                if (!res.ok) continue; // transient 5xx — try again next tick
                const data = await res.json();
                const status = data.order.status;
                const pStatus = data.payment_status;
                if (status === 'paid' || status === 'delivered') {
                    return { ok: true, order: data.order };
                }
                if (pStatus === 'failed' || pStatus === 'reversed') {
                    return { failed: true, order: data.order };
                }
            } catch {
                // network blip - just try again next tick
            }
        }
        return { timeout: true };
    }

    // Small helper used by the timeout screen so they can re-check without reloading
    async function recheckTimeoutOrder(orderId) {
        const checkBtn = document.getElementById('timeout-recheck');
        setBtn(checkBtn, 'Checking...');
        try {
            const res = await fetch(`${API_BASE}/api/orders/${orderId}/verify`, {
                method: 'POST', headers: authHeaders,
            });
            if (res.status === 401) { clearSession(); window.location.href = 'login.html'; return; }
            const data = await res.json();
            if (data.order && (data.order.status === 'paid' || data.order.status === 'delivered')) {
                showSuccess(data.order);
                return;
            }
            if (data.payment_status === 'failed' || data.payment_status === 'reversed') {
                showFailed(data.order);
                return;
            }
        } catch { /* fall through */ }
        resetBtn(checkBtn);
        showToast('Still waiting for confirmation. Try again in a moment.');
    }

    function showSuccess(order) {
        document.getElementById('success-details').innerHTML =
            `<strong>${product.item_name}</strong><br>` +
            `${order.qty} ${order.unit || ''} · ${formatKES(order.amount)}<br>` +
            `<small style="color:#888">Order #${order.id}</small>`;
        showState('success');
        document.getElementById('page-title').textContent = 'Order Confirmed';
    }

    function showFailed(order) {
        document.getElementById('failed-message').textContent =
            order && order.id
                ? `Order #${order.id} could not be paid. Check the phone number and try again.`
                : 'The payment was not completed. You can try again.';
        showState('failed');
    }

    function showTimeout(orderId) {
        document.getElementById('timeout-order-details').innerHTML =
            `Order <strong>#${orderId}</strong> is saved as pending.`;
        // Wire the "Check Now" button for this specific order
        const checkBtn = document.getElementById('timeout-recheck');
        checkBtn.onclick = () => recheckTimeoutOrder(orderId);
        showState('timeout');
    }

    // "Try Again" on the failed screen: go back to the form (form data preserved)
    document.getElementById('failed-retry').addEventListener('click', () => {
        showState('form');
        resetBtn(btn);
    });

    // ---- Submit: place order, then poll for confirmation ----
    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        msg.className = 'feedback';
        msg.textContent = '';

        const qty = currentQty();
        if (!qty) { qtyInput.focus(); return; }

        setBtn(btn, 'Preparing payment...');

        let orderId;
        try {
            const res = await fetch(`${API_BASE}/api/checkout`, {
                method: 'POST',
                headers: { ...authHeaders, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    product_id: product.id,
                    quantity: qty,
                    phone: phoneInput.value.trim(),
                    location: locationInput.value.trim(),
                    email: emailInput.value.trim() || null,
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(errorMessage(data, 'Could not start the payment.'));
            orderId = data.order_id;
        } catch (err) {
            // checkout itself failed: stay on the form so they can fix their input
            say(err.message, false);
            resetBtn(btn);
            return;
        }

        // Prompt was sent: switch to the live waiting screen
        showState('waiting');
        document.getElementById('page-title').textContent = 'Complete Payment';
        const waitingEl = document.getElementById('waiting-status');
        waitingEl.textContent = 'Sent! Check your phone for the M-Pesa prompt.';

        const result = await pollForPayment(orderId, 25, 3000, (i, total) => {
            waitingEl.textContent = `Checking... (${i}/${total})`;
        });

        if (result.ok) {
            showSuccess(result.order);
        } else if (result.failed) {
            showFailed(result.order);
        } else if (result.unauth) {
            clearSession();
            window.location.href = 'login.html';
        } else {
            showTimeout(orderId);
        }
    });
})();