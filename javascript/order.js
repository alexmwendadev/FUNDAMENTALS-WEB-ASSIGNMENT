// CHECKOUT: pick a quantity, then trigger the M-Pesa prompt.
(async function () {
    // the login token saved by the login page
    const token = localStorage.getItem('shamba_token');
    // send them to the login page and stop this script
    if (!token) { window.location.href = 'login.html'; return; }
    // the header that proves who the buyer is on every API call
    const authHeaders = { 'Authorization': `Bearer ${token}` };

    // the product id comes from the address, e.g. order.html?product=5
    const productId = new URLSearchParams(window.location.search).get('product');
    // no product chosen: back to the shop
    if (!productId) { window.location.href = 'products.html'; return; }

    // grab the page elements
    const summary = document.getElementById('product-summary');
    const form = document.getElementById('checkout-form');
    const qtyInput = document.getElementById('order-qty');
    const qtyError = document.getElementById('qty-error');
    const totalEl = document.getElementById('order-total');
    const phoneInput = document.getElementById('phone'); // <-- BACK
    const locationInput = document.getElementById('location');
    const emailInput = document.getElementById('email');
    const btn = document.getElementById('pay-btn');
    const msg = document.getElementById('checkout-msg');
    
    // elements for the new status UI
    const formContainer = document.getElementById('checkout-form-container');
    const statusContainer = document.getElementById('payment-status-container');
    const statusIcon = document.getElementById('status-icon');
    const statusTitle = document.getElementById('status-title');
    const statusText = document.getElementById('status-text');
    const statusActions = document.getElementById('status-actions');

    // shows a green (ok) or red (error) message under the form
    function say(text, ok) {
        msg.textContent = text;
        msg.className = 'feedback ' + (ok ? 'success' : 'error');
    }

    // product = what is being bought, me = the logged-in user
    let product, me;
    try {
        const [pRes, meRes] = await Promise.all([
            fetch(`${API_BASE}/api/products/${encodeURIComponent(productId)}`),
            fetch(`${API_BASE}/api/me`, { headers: authHeaders }),
        ]);
        if (meRes.status === 401) { clearSession(); window.location.href = 'login.html'; return; }
        if (!pRes.ok) { say('That product is no longer available. Taking you back to the shop...', false); setTimeout(() => { window.location.href = 'products.html'; }, 2000); return; }
        product = await pRes.json();
        me = await meRes.json();
    } catch {
        summary.textContent = 'Cannot connect to the backend. Is uvicorn running?';
        btn.disabled = true;
        return;
    }

    if (me.role === 'farmer') {
        say("Farmers can't place orders. Log in with a customer account to buy.", false);
        btn.disabled = true;
        setTimeout(() => { window.location.href = 'dashboard.html'; }, 2500);
        return;
    }
    
    if (product.stock <= 0) {
        summary.textContent = `${product.item_name} is out of stock.`;
        btn.disabled = true;
        qtyInput.disabled = true;
        return;
    }

    summary.textContent = `${product.item_name} · ${formatKES(product.unit_price)} / ${product.unit} · by ${product.farmer_username || 'the farmer'}`;
    qtyInput.min = 1;
    qtyInput.max = product.stock;
    qtyInput.value = 1;
    
    document.getElementById('qty-unit').textContent = product.unit;
    document.getElementById('qty-hint').textContent = `${product.stock} ${product.unit} available`;
    
    // Pre-fill the phone if they have one saved
    phoneInput.value = me.phone || '';
    emailInput.value = me.email || '';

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

    // Helper to build action buttons dynamically
    function createActionBtn(label, href, cls) {
        const a = document.createElement('a');
        a.href = href;
        a.className = 'btn ' + cls;
        a.textContent = label;
        return a;
    }

    // runs when the buyer presses the pay button
    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        msg.className = 'feedback';
        msg.textContent = '';

        const qty = currentQty();
        if (!qty) { qtyInput.focus(); return; }

        setBtn(btn, 'Sending prompt...');

        try {
            // Send the phone number to the backend
            const res = await fetch(`${API_BASE}/api/checkout`, {
                method: 'POST',
                headers: { ...authHeaders, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    product_id: product.id,
                    quantity: qty,
                    phone: phoneInput.value.trim(), // <-- BACK
                    location: locationInput.value.trim(),
                    email: emailInput.value.trim() || null,
                }),
            });
            const data = await res.json();
            
            if (!res.ok) {
                console.error("Checkout Error:", data);
                throw new Error(errorMessage(data, 'Could not start the payment.'));
            }

            // Switch UI to the waiting state
            formContainer.style.display = 'none';
            statusContainer.style.display = 'block';
            statusTitle.textContent = 'Check your phone';
            statusText.textContent = `We sent an M-Pesa prompt to ${phoneInput.value}. Please enter your PIN to complete the order.`;

            // Start polling the backend to check if they entered the PIN
            let checkCount = 0;
            const maxChecks = 20; // 20 * 3s = 60 seconds timeout
            
            const pollInterval = setInterval(async () => {
                checkCount++;
                
                try {
                    const vRes = await fetch(`${API_BASE}/api/orders/${data.order_id}/verify`, {
                        method: 'POST',
                        headers: authHeaders
                    });
                    
                    if (vRes.ok) {
                        const vData = await vRes.json();
                        
                        // Payment succeeded!
                        if (vData.order.status === 'paid' || vData.order.status === 'delivered') {
                            clearInterval(pollInterval);
                            statusIcon.className = 'status-icon ok';
                            statusIcon.textContent = '✓';
                            statusTitle.textContent = 'Payment Received!';
                            statusText.textContent = 'Thank you! The farmer has been notified and will arrange delivery.';
                            statusActions.append(
                                createActionBtn('View My Orders', 'customer-dashboard.html', 'main'),
                                createActionBtn('Keep Shopping', 'products.html', 'alt')
                            );
                            return;
                        }
                        
                        // Payment failed (e.g. they cancelled the prompt)
                        if (vData.payment_status === 'failed') {
                            clearInterval(pollInterval);
                            statusIcon.className = 'status-icon bad';
                            statusIcon.textContent = '!';
                            statusTitle.textContent = 'Payment Failed';
                            statusText.textContent = 'You have not been charged. Your order is saved, you can try again.';
                            statusActions.append(createActionBtn('Go to My Orders', 'customer-dashboard.html', 'main'));
                            return;
                        }
                    }
                } catch (err) {
                    // Ignore network blips during polling
                }

                // If it takes too long (60 seconds)
                if (checkCount >= maxChecks) {
                    clearInterval(pollInterval);
                    statusIcon.className = 'status-icon bad';
                    statusIcon.textContent = '?';
                    statusTitle.textContent = 'Still Waiting...';
                    statusText.textContent = "We haven't received confirmation yet. Check your dashboard to see if the payment went through.";
                    statusActions.append(createActionBtn('Go to My Orders', 'customer-dashboard.html', 'main'));
                }
            }, 3000); // Check every 3 seconds

        } catch (error) {
            say(error.message, false);
            resetBtn(btn);
        }
    });
})();