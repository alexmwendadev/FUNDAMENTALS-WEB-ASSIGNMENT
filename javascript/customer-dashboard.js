// Customer dashboard data loading, display, and actions.

// CUSTOMER DASHBOARD: my orders, with pay / check-payment actions.
// The Pay button no longer bounces the customer away: it waits for
// confirmation in-page and updates the row when the payment clears.
(async function () {
    const token = localStorage.getItem('shamba_token');
    if (!token) { window.location.href = 'login.html'; return; }
    const authHeaders = { 'Authorization': `Bearer ${token}` };

    const container = document.getElementById('customer-orders');
    const notice = document.getElementById('orders-msg');

    function say(text, ok) {
        notice.textContent = text;
        notice.className = 'feedback ' + (ok ? 'success' : 'error');
    }

    function cell(row, content) {
        const td = document.createElement('td');
        if (content instanceof Node) td.appendChild(content);
        else td.textContent = content;
        row.appendChild(td);
        return td;
    }

    // ---- Identify the user ----
    try {
        const res = await fetch(`${API_BASE}/api/me`, { headers: authHeaders });
        if (res.status === 401) { clearSession(); window.location.href = 'login.html'; return; }
        const me = await res.json();
        if (me.role === 'farmer') { window.location.href = 'dashboard.html'; return; }
        document.getElementById('dash-username').textContent = me.username;
    } catch {
        container.innerHTML = '<p class="empty-note">Cannot connect to the backend. Is uvicorn running?</p>';
        return;
    }

    async function fetchOrders() {
        const res = await fetch(`${API_BASE}/api/my-orders/buying`, { headers: authHeaders });
        if (!res.ok) throw new Error('Failed to load orders');
        return res.json();
    }

    // ---- Polling helper ----
    // 1.5s interval so the row updates fast. 40 attempts = ~60s total.
    // Returns { ok, order } | { failed } | { timeout } | { unauth }.
    async function pollForPayment(orderId, maxAttempts = 40, intervalMs = 1500) {
        for (let i = 1; i <= maxAttempts; i++) {
            await pause(intervalMs);
            try {
                const res = await fetch(`${API_BASE}/api/orders/${orderId}/verify`, {
                    method: 'POST', headers: authHeaders,
                });
                if (res.status === 401) return { unauth: true };
                if (!res.ok) continue;
                const data = await res.json();
                const status = data.order.status;
                const pStatus = data.payment_status;
                if (status === 'paid' || status === 'delivered') return { ok: true, order: data.order };
                if (pStatus === 'failed' || pStatus === 'reversed') return { failed: true, order: data.order };
            } catch { /* network blip - try again */ }
        }
        return { timeout: true };
    }

    // 'Pay now' — send the prompt, then poll the row until confirmed.
    // The button just says "Waiting for payment..." the whole time — no counters.
    async function payNow(order, btn) {
        setBtn(btn, 'Sending prompt...');
        try {
            const res = await fetch(`${API_BASE}/api/orders/${order.id}/pay`, { method: 'POST', headers: authHeaders });
            const data = await res.json();
            if (!res.ok) throw new Error(errorMessage(data, 'Could not start the payment.'));
        } catch (err) {
            say(err.message, false);
            resetBtn(btn);
            return;
        }

        say('✅ Prompt sent! Enter your M-Pesa PIN on your phone.', true);
        setBtn(btn, 'Waiting for payment...');

        const result = await pollForPayment(order.id);

        if (result.ok) {
            say(`✅ Order #${order.id} confirmed! Thank you.`, true);
            render(await fetchOrders());
        } else if (result.failed) {
            say(`❌ Payment for order #${order.id} failed. Try again or use a different number.`, false);
            setBtn(btn, 'Try Again', false);
            btn.disabled = false;
        } else if (result.unauth) {
            clearSession(); window.location.href = 'login.html';
        } else {
            say(`Still waiting for confirmation on order #${order.id}. Tap "Check payment" in a moment.`, false);
            setBtn(btn, 'Check payment', false);
            btn.disabled = false;
        }
    }

    // 'Check payment' — one-shot verify, refreshes the table
    async function checkPayment(order, btn) {
        btn.disabled = true;
        btn.textContent = 'Checking…';
        try {
            const res = await fetch(`${API_BASE}/api/orders/${order.id}/verify`, { method: 'POST', headers: authHeaders });
            const data = await res.json();
            if (!res.ok) throw new Error(errorMessage(data, 'Could not check the payment.'));
            say(data.order.status === 'pending'
                ? `Order #${order.id} is still waiting for payment.`
                : `Order #${order.id} is confirmed. Thank you!`,
                data.order.status !== 'pending');
            render(await fetchOrders());
        } catch (err) {
            say(err.message, false);
            btn.disabled = false;
            btn.textContent = 'Check payment';
        }
    }

    // Draw the whole orders table (or an empty state)
    function render(orders) {
        container.textContent = '';
        if (orders.length === 0) {
            const box = document.createElement('div');
            box.className = 'empty-note';
            const p = document.createElement('p');
            p.style.marginBottom = '15px';
            p.textContent = "You haven't placed any orders yet.";
            const a = document.createElement('a');
            a.href = 'products.html';
            a.className = 'btn main';
            a.textContent = 'Browse Marketplace';
            box.append(p, a);
            container.appendChild(box);
            return;
        }

        const wrap = document.createElement('div');
        wrap.className = 'dash-table-scroll';
        const table = document.createElement('table');
        table.className = 'dash-table';

        const headRow = document.createElement('tr');
        ['Order', 'Product', 'Qty', 'Total', 'Date', 'Status', ''].forEach(h => {
            const th = document.createElement('th');
            th.textContent = h;
            headRow.appendChild(th);
        });
        const thead = document.createElement('thead');
        thead.appendChild(headRow);
        const tbody = document.createElement('tbody');

        orders.forEach(o => {
            const tr = document.createElement('tr');
            const idStrong = document.createElement('strong');
            idStrong.textContent = `#${o.id}`;
            cell(tr, idStrong);
            cell(tr, o.product_name);
            cell(tr, o.qty ? `${o.qty} ${o.unit || ''}`.trim() : '—');
            cell(tr, formatKES(o.amount));
            cell(tr, o.created_at ? new Date(o.created_at).toLocaleDateString() : 'N/A');

            const statusCell = cell(tr, statusPill(o.status));
            if (o.status === 'pending' && o.payment_status === 'failed') {
                const hint = document.createElement('small');
                hint.className = 'hint';
                hint.style.display = 'block';
                hint.textContent = 'Last payment attempt failed';
                statusCell.appendChild(hint);
            }

            const actions = document.createElement('div');
            actions.className = 'table-actions';
            if (o.status === 'pending') {
                const pay = document.createElement('button');
                pay.className = 'btn main small';
                pay.textContent = 'Pay now';
                pay.addEventListener('click', () => payNow(o, pay));
                actions.appendChild(pay);

                if (o.payment_status) {
                    const check = document.createElement('button');
                    check.className = 'btn alt small';
                    check.textContent = 'Check payment';
                    check.addEventListener('click', () => checkPayment(o, check));
                    actions.appendChild(check);
                }
            }
            cell(tr, actions);
            tbody.appendChild(tr);
        });

        table.append(thead, tbody);
        wrap.appendChild(table);
        container.appendChild(wrap);
    }

    // On page load, silently re-check the newest pending orders (in case a
    // webhook from IntaSend was missed). Only 3 at a time so we don't hammer
    // the IntaSend API.
    async function autoVerify(orders) {
        const waiting = orders.filter(o => o.status === 'pending' && o.payment_status).slice(0, 3);
        let changed = false;
        for (const o of waiting) {
            try {
                const res = await fetch(`${API_BASE}/api/orders/${o.id}/verify`, {
                    method: 'POST', headers: authHeaders,
                });
                if (res.ok && (await res.json()).order.status !== 'pending') {
                    changed = true;
                    say(`Order #${o.id} is confirmed. Thank you!`, true);
                }
            } catch { /* ignore and move on */ }
        }
        if (changed) render(await fetchOrders());
    }

    try {
        const orders = await fetchOrders();
        render(orders);
        autoVerify(orders);
    } catch {
        container.innerHTML = '<p class="empty-note" style="color: #d93025;">Error loading orders. Please try again later.</p>';
    }
})();