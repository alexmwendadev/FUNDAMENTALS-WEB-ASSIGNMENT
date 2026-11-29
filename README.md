# Shamba Fresh — Codebase Reading Guide

This guide is written to help you read the project and understand how its pages and code communicate. The existing application logic, routes, request keys, input names, and data structures are retained.

## Project files

### Frontend pages (HTML)
- `index.html`: storefront landing page.
- `products.html`: product catalogue.
- `order.html`: checkout and payment result states.
- `login.html` and `signup.html`: account access and creation.
- `forgot-password.html` and `reset-password.html`: account recovery.
- `profile.html`: account profile.
- `dashboard.html`: farmer management dashboard.
- `customer-dashboard.html`: customer dashboard.
- `contact.html`: contact form and contact information.

HTML describes the page structure—headings, forms, inputs, buttons, navigation, and message areas. Element IDs and input names are connection points used by JavaScript; changing them can break those connections.

### Browser scripts (`javascript/`)
- `config.js`: shared API settings and helpers, including token handling, API error messages, and button feedback.
- `auth.js`: signup, login, password feedback, farmer-only form fields, and authentication page flow.
- `main.js`: general storefront interactions.
- `products.js`: loading and presenting the product catalogue and its controls.
- `order.js`: checkout, quantities, payment initiation, payment status, and checkout feedback.
- `dashboard.js`: farmer-side account, product, upload, and order actions.
- `customer-dashboard.js`: customer dashboard information and actions.
- `profile.js`: profile display and updates.
- `contact.js`: contact-message submission and response feedback.

A normal browser request works like this: a person interacts with a form/button; the script reads the fields; `fetch()` sends a request to the API; the API returns a response; and the script updates the page with success, error, loading, or next-step feedback.

### Stylesheets (`css/`)
- `foundation.css`: shared base rules and layout foundations.
- `authentication.css`: login/signup/recovery styling.
- `storefront-contact.css`: storefront and contact styling.
- `dashboard.css`: dashboard styling.
- `responsive.css`: screen-size adjustments.
- `checkout-payments.css`: checkout/payment appearance.
- `interface-utilities.css`: reusable utility styles.
- `style.css`: general site styles.

CSS controls presentation (colour, spacing, layout, sizes, and responsive behaviour), not API requests or business calculations.

## Backend (`backend/`)
- `main.py`: FastAPI entry point and API routes. It receives requests, checks access, coordinates other modules, and returns JSON/status responses.
- `auth.py`: password hashing and signed access tokens.
- `config.py`: environment-based configuration and defaults.
- `database.py`: database engine, session factory, and shared SQLAlchemy base.
- `models.py`: database tables and relationships.
- `schemas.py`: validation and request/response data shapes.
- `services.py`: validation, normalization, calculations, and payment-settlement rules.
- `migrations.py`: database compatibility updates.
- `email_service.py`: email templates and notification sending.
- `intasend_service.py`: IntaSend payment operations.
- `storage.py`: image storage and cleanup.
- `requirements.txt`: packages needed by the backend.

## Main workflows

### Signup and login
The frontend collects account details and sends them to the API. The backend validates the data, hashes passwords before storing them, or verifies the stored hash for login. A signed access token is returned for authenticated browser requests.

### Products
The browser asks the API for product information. The backend reads the database and returns product data. Farmer actions use protected routes and validation before records are saved.

### Orders and payments
The checkout page sends the selected item and quantity. The backend checks stock and price, calculates the order total, and records the order/payment. The payment adapter communicates with the provider; the service layer interprets payment status and updates related records. Emails can notify the customer and farmer.

### Images
Image uploads are passed to the storage module, which uses the configured storage destination and returns the saved image location. Cleanup functions remove images when the application requests it.

### Contact and email
The contact form sends a message to the API. The email helper formats and sends it through the configured provider. Email failure is handled separately from the main request.

## Python terms
- `import`: makes another module/library available.
- `def`: defines a reusable function.
- `async def`: defines an asynchronous function/route.
- `if`: chooses a code path based on a condition.
- `try` / `except`: handles operations that may raise an error.
- `return`: gives a result back to the caller.
- `raise`: signals an error to be handled by the caller.
- `class`: groups related data/behaviour or creates a custom type.
- `# comment`: explanation for a human reader; it is not executed.

## JavaScript terms
- `const`: a binding that is not reassigned.
- `let`: a binding that can be reassigned.
- `document.getElementById()`: locates a page element by ID.
- `addEventListener()`: attaches a response to an event such as click, input, or submit.
- `fetch()`: sends a network request.
- `async` / `await`: allows the script to wait for asynchronous work such as a network request.
- `JSON.stringify()`: converts an object into JSON text.
- `response.json()`: reads a response body as JSON.
- `classList`: adds/removes CSS classes.
- `textContent`: places text into an element.

## Credentials
Private local credential files and the virtual environment are excluded from this archive. Configure your own environment values before running the backend; do not share real API keys or secret keys.

## Scope
This pass adds explanations and adjusts a few user-facing sentences to sound more courteous. No executable application logic, route, key, input name, or data structure was intentionally changed. No code tests or runtime checks were run, as requested.
