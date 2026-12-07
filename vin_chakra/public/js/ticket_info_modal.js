// Inject a "Ticket Info (Popup)" button on Helpdesk Ticket detail pages
// Allows viewing and editing all ticket info & custom fields in a modal popup.
// Customer field behaves like the Ticket-Support widget: search combo plus
// a read-only "Customer Details" card (name, ID, mobile, address). No
// Create/Edit Customer buttons — view-only, kept simple.

(function () {
    let activeTicketId = null;

    function getTicketIdFromUrl() {
        const match = window.location.pathname.match(/\/helpdesk\/tickets\/([^/?#]+)/);
        return match ? match[1] : null;
    }

    function injectTicketInfoButton() {
        const ticketId = getTicketIdFromUrl();
        if (!ticketId) {
            removeExistingModal();
            return;
        }

        activeTicketId = ticketId;

        // Prevent duplicate buttons
        if (document.getElementById('ct-btn-open-ticket-info-modal')) {
            return;
        }

        const btn = document.createElement('button');
        btn.id = 'ct-btn-open-ticket-info-modal';
        btn.type = 'button';
        btn.innerHTML = '✏️ Edit Ticket Info (Popup)';

        // Styling for modern pill button
        Object.assign(btn.style, {
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            padding: '5px 12px',
            backgroundColor: '#2563eb',
            color: '#ffffff',
            border: 'none',
            borderRadius: '6px',
            cursor: 'pointer',
            fontWeight: '600',
            fontSize: '12px',
            boxShadow: '0 2px 4px rgba(37, 99, 235, 0.25)',
            transition: 'all 0.2s ease-in-out',
            marginLeft: '8px',
            zIndex: '10'
        });

        btn.onmouseenter = () => { btn.style.backgroundColor = '#1d4ed8'; };
        btn.onmouseleave = () => { btn.style.backgroundColor = '#2563eb'; };

        btn.onclick = (e) => {
            e.preventDefault();
            e.stopPropagation();
            openTicketInfoModal(activeTicketId);
        };

        // Search for Ticket Info section header
        let targetContainer = null;
        const allSpans = document.querySelectorAll('span, div, h3, h4');
        for (let el of allSpans) {
            if (el.children.length === 0 && el.textContent && el.textContent.trim() === "Ticket Info") {
                targetContainer = el.parentElement;
                break;
            }
        }

        if (targetContainer) {
            targetContainer.style.display = 'flex';
            targetContainer.style.alignItems = 'center';
            targetContainer.style.justifyContent = 'space-between';
            targetContainer.appendChild(btn);
        } else {
            // Header bar fallback
            let headerRight = document.querySelector('header .shrink-0') || document.querySelector('header .flex-1') || document.querySelector('header');
            if (headerRight) {
                btn.style.marginRight = '10px';
                headerRight.appendChild(btn);
            } else {
                // Fixed floating button fallback
                btn.style.position = 'fixed';
                btn.style.top = '14px';
                btn.style.right = '120px';
                btn.style.zIndex = '9999';
                document.body.appendChild(btn);
            }
        }
    }

    function removeExistingModal() {
        const existing = document.getElementById('ct-ticket-modal-overlay');
        if (existing) existing.remove();
    }

    function getCsrfToken() {
        return window.csrf_token || (window.boot && window.boot.csrf_token) || '';
    }

    async function openTicketInfoModal(ticketId) {
        removeExistingModal();

        // Create overlay
        const overlay = document.createElement('div');
        overlay.id = 'ct-ticket-modal-overlay';
        Object.assign(overlay.style, {
            position: 'fixed',
            top: '0',
            left: '0',
            width: '100vw',
            height: '100vh',
            backgroundColor: 'rgba(15, 23, 42, 0.65)',
            backdropFilter: 'blur(4px)',
            zIndex: '99999',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '16px'
        });

        // Create modal content container
        const modal = document.createElement('div');
        modal.id = 'ct-ticket-modal-box';
        Object.assign(modal.style, {
            backgroundColor: '#ffffff',
            borderRadius: '12px',
            width: '100%',
            maxWidth: '850px',
            maxHeight: '90vh',
            boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.1), 0 10px 10px -5px rgba(0, 0, 0, 0.04)',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            fontFamily: 'Inter, system-ui, -apple-system, sans-serif'
        });

        modal.innerHTML = `
            <div style="padding: 16px 20px; border-bottom: 1px solid #e2e8f0; display: flex; align-items: center; justify-content: space-between; background-color: #f8fafc;">
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-size: 18px;">📋</span>
                    <h3 style="margin: 0; font-size: 16px; font-weight: 700; color: #0f172a;">Ticket Info #${ticketId}</h3>
                </div>
                <button id="ct-modal-close-btn" style="background: none; border: none; font-size: 20px; cursor: pointer; color: #64748b; line-height: 1;">&times;</button>
            </div>
            
            <div style="padding: 12px 20px; background-color: #ffffff; border-bottom: 1px solid #f1f5f9;">
                <input type="text" id="ct-modal-search-input" placeholder="🔍 Search ticket fields (e.g. Subject, Customer, Status, Machine)..." 
                    style="width: 100%; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; outline: none; box-sizing: border-box;">
            </div>

            <div id="ct-modal-body" style="padding: 20px; overflow-y: auto; flex: 1;">
                <div style="text-align: center; padding: 40px 0; color: #64748b;">
                    <div style="display: inline-block; width: 24px; height: 24px; border: 3px solid #cbd5e1; border-top-color: #2563eb; border-radius: 50%; animation: ct-spin 0.8s linear infinite;"></div>
                    <p style="margin-top: 12px; font-size: 13px;">Loading ticket details...</p>
                </div>
            </div>

            <div style="padding: 14px 20px; border-top: 1px solid #e2e8f0; display: flex; align-items: center; justify-content: flex-end; gap: 10px; background-color: #f8fafc;">
                <button id="ct-modal-cancel-btn" style="padding: 8px 16px; background-color: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; border-radius: 6px; font-weight: 600; font-size: 13px; cursor: pointer;">Cancel</button>
                <button id="ct-modal-save-btn" style="padding: 8px 18px; background-color: #2563eb; color: #ffffff; border: none; border-radius: 6px; font-weight: 600; font-size: 13px; cursor: pointer; display: flex; align-items: center; gap: 6px;">
                    💾 Save Changes
                </button>
            </div>
            
            <style>
                @keyframes ct-spin {
                    0% { transform: rotate(0deg); }
                    100% { transform: rotate(360deg); }
                }
                .ct-combo-list-item:hover { background: #f1f5f9; }
                .ct-modal-grid { container-type: inline-size; }
                /* With three columns, Assignee takes the two cells beside Customer and Branch
                   sits under it, beside the Customer Details card. The last row is the flexible
                   one, so that card's height goes below Branch instead of between the two. */
                .ct-modal-grid:has(.ct-customer-field-item) { grid-template-rows: auto auto auto 1fr; }
                @container (min-width: 748px) {
                    .ct-assignee-field-item { grid-column: span 2; }
                    .ct-customer-field-item { grid-row: span 2; }
                }
                .ct-assignee-box:focus-within { box-shadow: 0 0 0 1px #2563eb; }
            </style>
        `;

        overlay.appendChild(modal);
        document.body.appendChild(overlay);

        document.getElementById('ct-modal-close-btn').onclick = () => overlay.remove();
        document.getElementById('ct-modal-cancel-btn').onclick = () => overlay.remove();

        // Fetch data from backend (never from the HTTP cache: the popup must show the saved assignees)
        try {
            const resp = await fetch(`/api/method/vin_chakra.api.get_ticket_info?ticket_name=${encodeURIComponent(ticketId)}`, {
                cache: 'no-store',
                headers: {
                    'X-Frappe-CSRF-Token': getCsrfToken()
                }
            });

            const data = await resp.json();
            if (data.message && data.message.status === "success") {
                renderModalFields(data.message);
            } else {
                const err = (data.message && data.message.message) || data.exception || "Failed to load ticket data";
                document.getElementById('ct-modal-body').innerHTML = `
                    <div style="padding: 20px; color: #ef4444; background-color: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; font-size: 13px;">
                        ⚠️ Error: ${err}
                    </div>
                `;
            }
        } catch (e) {
            document.getElementById('ct-modal-body').innerHTML = `
                <div style="padding: 20px; color: #ef4444; background-color: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; font-size: 13px;">
                    ⚠️ Error loading ticket info: ${e.message}
                </div>
            `;
        }
    }

    /* ── Customer combo + details card (mirrors the Ticket-Support widget) ── */

    function renderCustomerDetailsCard(customerId, customerLabel, parentEl) {
        if (!parentEl || !customerId) return;
        let card = parentEl.querySelector('.ct-customer-details-card');
        if (!card) {
            card = document.createElement('div');
            card.className = 'ct-customer-details-card';
            Object.assign(card.style, {
                marginTop: '10px',
                padding: '14px 16px',
                border: '1px solid #e5e7eb',
                borderRadius: '10px',
                background: '#ffffff',
                boxShadow: '0 1px 3px rgba(0,0,0,0.06)',
                fontSize: '13px',
                lineHeight: '1.9'
            });
            parentEl.appendChild(card);
        }
        card.innerHTML = `
            <div style="display:flex; align-items:center; gap:8px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px dashed #e2e8f0;">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#2563eb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path>
                    <circle cx="12" cy="7" r="4"></circle>
                </svg>
                <strong style="color:#1e293b; font-size:13px;">Customer Details</strong>
            </div>
            <div><strong style="color:#334155;">Name:</strong> <span class="ct-cust-name" style="color:#475569;">${escapeHtml(customerLabel)}</span></div>
            <div><strong style="color:#334155;">ID:</strong> <span style="color:#475569;">${escapeHtml(customerId)}</span></div>
            <div class="ct-cust-mobile-row" style="display:none;"><strong style="color:#334155;">Mobile:</strong> <span class="ct-cust-mobile" style="color:#475569;"></span></div>
            <div class="ct-cust-sec-mobile-row" style="display:none;"><strong style="color:#334155;">Sec. Mobile:</strong> <span class="ct-cust-sec-mobile" style="color:#475569;"></span></div>
            <div class="ct-cust-address-row" style="display:none;"><strong style="color:#334155;">Address:</strong> <span class="ct-cust-address" style="color:#475569;"></span></div>
        `;

        fetch(`/api/method/vin_chakra.api.get_customer_details?customer=${encodeURIComponent(customerId)}`)
            .then(r => r.json())
            .then(res => {
                const c = res && res.message && res.message.status === 'success' && res.message.customer;
                if (!c) return;
                if (c.customer_name) card.querySelector('.ct-cust-name').textContent = c.customer_name;
                if (c.mobile_no) {
                    card.querySelector('.ct-cust-mobile').textContent = c.mobile_no;
                    card.querySelector('.ct-cust-mobile-row').style.display = 'block';
                }
                if (c.secondary_phone) {
                    card.querySelector('.ct-cust-sec-mobile').textContent = c.secondary_phone;
                    card.querySelector('.ct-cust-sec-mobile-row').style.display = 'block';
                }
                const addr = [c.address_line1, c.city, c.state].filter(Boolean).join(', ');
                if (addr) {
                    card.querySelector('.ct-cust-address').textContent = addr;
                    card.querySelector('.ct-cust-address-row').style.display = 'block';
                }
            })
            .catch(err => console.warn('Could not fetch customer details:', err));
    }

    function initCustomerField(container, doc, rawOptions) {
        const input = container.querySelector('[data-customer-input]');
        if (!input) return;
        const fieldItem = input.closest('.ct-modal-field-item');

        const options = (rawOptions || []).map(o => typeof o === 'object'
            ? {
                value: o.value || o.name,
                label: o.label || o.customer_name || o.value || o.name,
                mobile_no: o.mobile_no || ''
            }
            : { value: o, label: o, mobile_no: '' });

        input.dataset.value = doc.customer || '';

        const list = document.createElement('div');
        list.className = 'ct-combo-list';
        Object.assign(list.style, {
            position: 'fixed', zIndex: '100002', background: '#fff',
            border: '1px solid #cbd5e1', borderRadius: '8px',
            boxShadow: '0 10px 25px -5px rgba(0,0,0,0.15)',
            maxHeight: '240px', overflowY: 'auto', display: 'none'
        });
        document.body.appendChild(list);

        const positionList = () => {
            const r = input.getBoundingClientRect();
            list.style.left = r.left + 'px';
            list.style.top = (r.bottom + 4) + 'px';
            list.style.width = Math.max(r.width, 280) + 'px';
        };
        const openList = () => { positionList(); list.style.display = 'block'; };
        const closeList = () => { list.style.display = 'none'; };

        const renderList = (q) => {
            q = (q || '').trim().toLowerCase();
            list.innerHTML = '';

            options
                .filter(o => !q || o.label.toLowerCase().includes(q) || (o.mobile_no || '').toLowerCase().includes(q))
                .forEach(o => {
                    const item = document.createElement('div');
                    item.className = 'ct-combo-list-item';
                    item.textContent = o.label;
                    Object.assign(item.style, { padding: '8px 12px', fontSize: '13px', cursor: 'pointer' });
                    item.addEventListener('mousedown', e => {
                        e.preventDefault();
                        input.value = o.label;
                        input.dataset.value = o.value;
                        closeList();
                        renderCustomerDetailsCard(o.value, o.label, fieldItem);
                    });
                    list.appendChild(item);
                });
        };

        input.addEventListener('focus', () => { renderList(input.value); openList(); });
        input.addEventListener('input', () => { delete input.dataset.value; renderList(input.value); openList(); });
        input.addEventListener('blur', () => setTimeout(closeList, 150));

        const reposition = () => { if (list.style.display === 'block') positionList(); };
        window.addEventListener('scroll', reposition, true);
        window.addEventListener('resize', reposition);

        if (doc.customer) {
            renderCustomerDetailsCard(doc.customer, doc.customer, fieldItem);
        }
    }

    /* ── Assignee multi-select: the ticket's real assignees, as in the core Assignee panel ── */

    function initAssigneeField(container, assignment) {
        const fieldItem = container.querySelector('.ct-assignee-field-item');
        if (!fieldItem) return null;

        const box = fieldItem.querySelector('.ct-assignee-box');
        const input = fieldItem.querySelector('.ct-assignee-input');
        const clearBtn = fieldItem.querySelector('.ct-assignee-clear');
        const note = fieldItem.querySelector('.ct-assignee-note');
        const canAssign = !!assignment.can_assign;

        // Current assignees are listed first and stay listed even if they could not be
        // assigned anew (e.g. auto-assigned Chief Technicians without an HD Agent record),
        // so nobody is dropped unless they are unticked.
        const initial = (assignment.assignees || []).map(a => a.value);
        const eligible = new Set((assignment.options || []).map(o => o.value));
        const labels = {};
        const options = [];
        (assignment.assignees || []).concat(assignment.options || []).forEach(o => {
            if (o.value in labels) return;
            labels[o.value] = o.label || o.value;
            options.push({ value: o.value, label: labels[o.value] });
        });

        let selected = [...initial];
        let visible = [];
        let highlighted = 0;
        let allowed = null;
        let previewing = false;

        const getChanges = () => canAssign
            ? { assign: selected.filter(v => !initial.includes(v)), unassign: initial.filter(v => !selected.includes(v)) }
            : { assign: [], unassign: [] };
        const describe = values => values.length <= 2
            ? values.map(v => labels[v] || v).join(', ')
            : `${values.length} people`;

        const list = document.createElement('div');
        list.className = 'ct-combo-list';
        Object.assign(list.style, {
            position: 'fixed', zIndex: '100002', background: '#fff',
            border: '1px solid #cbd5e1', borderRadius: '8px',
            boxShadow: '0 10px 25px -5px rgba(0,0,0,0.15)',
            maxHeight: '240px', overflowY: 'auto', display: 'none'
        });
        // Inside the overlay, so it is removed together with the modal
        (fieldItem.closest('#ct-ticket-modal-overlay') || document.body).appendChild(list);
        // Keep focus in the search input while clicking rows or the list's scrollbar
        list.addEventListener('mousedown', e => e.preventDefault());

        const renderNote = () => {
            let text = '';
            let color = '#64748b';
            if (!canAssign) {
                text = assignment.read_only_reason || '';
            } else {
                const { assign, unassign } = getChanges();
                const parts = [];
                if (assign.length) parts.push(`assign ${describe(assign)}`);
                if (unassign.length) parts.push(`unassign ${describe(unassign)}`);
                if (parts.length) {
                    text = `On save: ${parts.join(' · ')}`;
                    color = '#b45309';
                }
            }
            note.textContent = text;
            note.style.color = color;
            note.style.display = text ? 'block' : 'none';
        };

        const renderChips = () => {
            box.querySelectorAll('.ct-assignee-chip, .ct-assignee-empty').forEach(el => el.remove());
            selected.forEach(value => {
                const chip = document.createElement('span');
                chip.className = 'ct-assignee-chip';
                chip.title = value;
                Object.assign(chip.style, {
                    display: 'inline-flex', alignItems: 'center', gap: '2px', maxWidth: '100%',
                    padding: canAssign ? '2px 4px 2px 9px' : '2px 9px', borderRadius: '999px',
                    background: '#eff6ff', border: '1px solid #bfdbfe', color: '#1e3a8a',
                    fontSize: '12px', fontWeight: '500', lineHeight: '18px', boxSizing: 'border-box'
                });
                const name = document.createElement('span');
                name.textContent = labels[value] || value;
                Object.assign(name.style, { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' });
                chip.appendChild(name);
                if (canAssign) {
                    const remove = document.createElement('button');
                    remove.type = 'button';
                    remove.innerHTML = '&times;';
                    remove.title = `Unassign ${labels[value] || value}`;
                    Object.assign(remove.style, {
                        padding: '0 3px', background: 'none', border: 'none', color: '#64748b',
                        cursor: 'pointer', fontSize: '15px', lineHeight: '1'
                    });
                    // Don't let the box's mousedown focus the input and open the list
                    remove.addEventListener('mousedown', e => { e.preventDefault(); e.stopPropagation(); });
                    remove.addEventListener('click', () => toggle(value));
                    chip.appendChild(remove);
                }
                box.insertBefore(chip, input);
            });
            if (!canAssign && !selected.length) {
                const empty = document.createElement('span');
                empty.className = 'ct-assignee-empty';
                empty.textContent = 'No one assigned';
                Object.assign(empty.style, { fontSize: '13px', color: '#94a3b8' });
                box.insertBefore(empty, input);
            }
            input.placeholder = selected.length ? 'Add agent...' : 'No one assigned. Search agents...';
            clearBtn.style.display = canAssign && selected.length ? 'inline' : 'none';
            renderNote();
        };

        const renderList = () => {
            const q = input.value.trim().toLowerCase();
            visible = options.filter(o =>
                (!allowed || allowed.has(o.value)) &&
                (!q || o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q)));
            highlighted = Math.max(0, Math.min(highlighted, visible.length - 1));
            list.innerHTML = '';

            if (!visible.length) {
                const empty = document.createElement('div');
                empty.textContent = options.length ? 'No matching agents' : 'No eligible agents available';
                Object.assign(empty.style, { padding: '10px 12px', fontSize: '13px', color: '#64748b' });
                list.appendChild(empty);
                return;
            }

            visible.forEach((o, idx) => {
                const row = document.createElement('div');
                row.className = 'ct-combo-list-item';
                Object.assign(row.style, {
                    display: 'flex', alignItems: 'center', gap: '8px', padding: '7px 12px',
                    fontSize: '13px', cursor: 'pointer', background: idx === highlighted ? '#f1f5f9' : ''
                });
                const check = document.createElement('input');
                check.type = 'checkbox';
                check.tabIndex = -1;
                check.checked = selected.includes(o.value);
                Object.assign(check.style, { margin: '0', flexShrink: '0', pointerEvents: 'none' });
                const name = document.createElement('span');
                name.textContent = o.label;
                Object.assign(name.style, { color: '#1e293b', whiteSpace: 'nowrap' });
                row.append(check, name);
                if (o.label !== o.value) {
                    const id = document.createElement('span');
                    id.textContent = o.value;
                    Object.assign(id.style, {
                        marginLeft: 'auto', minWidth: '0', color: '#94a3b8', fontSize: '11px',
                        overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'
                    });
                    row.appendChild(id);
                }
                row.addEventListener('click', () => {
                    highlighted = idx;
                    toggle(o.value);
                });
                list.appendChild(row);
            });
        };

        const positionList = () => {
            const r = box.getBoundingClientRect();
            list.style.left = r.left + 'px';
            list.style.width = Math.max(r.width, 280) + 'px';
            // Open upwards when there is no room below
            const spaceBelow = window.innerHeight - r.bottom - 8;
            const height = list.offsetHeight;
            list.style.top = (height > spaceBelow && r.top > spaceBelow ? r.top - 4 - height : r.bottom + 4) + 'px';
        };
        const openList = () => {
            renderList();
            list.style.display = 'block';
            positionList();
        };
        const closeList = () => {
            list.style.display = 'none';
            input.value = '';
        };

        const toggle = value => {
            selected = selected.includes(value) ? selected.filter(v => v !== value) : [...selected, value];
            renderChips();
            if (list.style.display === 'block') {
                renderList();
                positionList();
            }
        };

        if (canAssign) {
            box.addEventListener('mousedown', e => {
                if (e.target === input) return;
                e.preventDefault();
                input.focus();
                openList();
            });
            input.addEventListener('focus', openList);
            input.addEventListener('input', () => { highlighted = 0; openList(); });
            input.addEventListener('blur', () => setTimeout(() => {
                if (document.activeElement !== input) closeList();
            }, 150));
            input.addEventListener('keydown', e => {
                if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                    e.preventDefault();
                    if (list.style.display !== 'block') return openList();
                    highlighted = Math.max(0, Math.min(visible.length - 1, highlighted + (e.key === 'ArrowDown' ? 1 : -1)));
                    renderList();
                    if (list.children[highlighted]) list.children[highlighted].scrollIntoView({ block: 'nearest' });
                } else if (e.key === 'Enter') {
                    e.preventDefault();
                    if (list.style.display === 'block' && visible[highlighted]) toggle(visible[highlighted].value);
                } else if (e.key === 'Escape') {
                    closeList();
                }
            });
            clearBtn.addEventListener('click', () => {
                selected = [];
                renderChips();
            });

            // Follow the box when the modal body scrolls or the window resizes
            const reposition = () => {
                if (!list.isConnected) {
                    window.removeEventListener('resize', reposition);
                    return;
                }
                if (list.style.display === 'block') positionList();
            };
            container.addEventListener('scroll', reposition);
            window.addEventListener('resize', reposition);
        } else {
            input.style.display = 'none';
            Object.assign(box.style, { backgroundColor: '#f8fafc', cursor: 'default' });
        }

        renderChips();

        return {
            getChanges,
            // The list only offers eligible agents (besides current assignees); the server re-checks
            validate() {
                // The server decides the assignees when the Branch changes, so nothing to check here
                if (previewing) return '';
                const ineligible = getChanges().assign.filter(v => !eligible.has(v));
                return ineligible.length ? `${describe(ineligible)} cannot be assigned to this ticket.` : '';
            },
            removesEveryone: () => canAssign && initial.length > 0 && selected.length === 0,
            // Branch changed: show the branch's chief(s) and the core team , as enforce_branch_assignment assigns them on save.
            preview(chiefs, keep) {
                if (!canAssign) return;
                previewing = true;
                const all = (keep || []).concat(chiefs || []);
                all.forEach(c => {
                    if (!(c.value in labels)) {
                        labels[c.value] = c.label || c.value;
                        options.push({ value: c.value, label: labels[c.value] });
                    }
                    eligible.add(c.value);
                });
                selected = all.map(c => c.value);
                renderChips();
                const noteEl = fieldItem.querySelector('.ct-assignee-note');
                noteEl.textContent = (chiefs || []).length
                    ? 'Branch changed: on save the branch Chief Technician and the core team will be assigned'
                    : 'Branch changed: no Chief Technician found for this branch; only the core team will be assigned';
                noteEl.style.color = '#b45309';
                noteEl.style.display = 'block';
            },
            // Branch back to the saved one: original assignees again
            restore() {
                previewing = false;
                selected = [...initial];
                renderChips();
            },
            // Called when the Branch changes: only that branch's technicians and its
            // Chief Technician(s) ({value, label} items) are offered in the list
            setAllowed(users) {
                (users || []).forEach(u => {
                    if (typeof u !== 'object' || !u.value) return;
                    if (!(u.value in labels)) {
                        labels[u.value] = u.label || u.value;
                        options.push({ value: u.value, label: labels[u.value] });
                    }
                    eligible.add(u.value);
                });
                allowed = users ? new Set(users.map(u => (typeof u === 'object' ? u.value : u))) : null;
                if (list.style.display === 'block') {
                    renderList();
                    positionList();
                }
            }
        };
    }

    function renderModalFields(ticketData) {
        const doc = ticketData.doc || {};
        const fields = ticketData.fields || [];
        const optionsMap = ticketData.options || {};
        const bodyEl = document.getElementById('ct-modal-body');

        const coreFieldnames = ticketData.core_fields || ["subject", "status", "priority", "ticket_type", "agent_group", "raised_by", "customer", "custom_branch"];

        const coreGroup = [];
        const templateGroup = [];
        const tableGroup = [];

        fields.forEach(f => {
            if (f.fieldtype === 'Table') {
                tableGroup.push(f);
            } else if (coreFieldnames.includes(f.fieldname)) {
                coreGroup.push(f);
            } else {
                templateGroup.push(f);
            }
        });

        // Assignee is not a ticket field: it edits the ticket's assignments, the same
        // data as the core Assignee panel. It goes right after Customer, so it sits beside it.
        const assignment = ticketData.assignment;
        if (assignment) {
            const customerIndex = coreGroup.findIndex(f => f.fieldname === 'customer');
            coreGroup.splice(customerIndex + 1, 0, { fieldname: 'assignee', label: 'Assignee', fieldtype: 'Assignee' });
        }

        function createCustomerFieldHtml(f) {
            const val = doc[f.fieldname] !== undefined && doc[f.fieldname] !== null ? doc[f.fieldname] : '';
            return `
                <div class="ct-modal-field-item ct-customer-field-item" data-search="${escapeHtml((f.label + ' ' + f.fieldname).toLowerCase())}" style="display: flex; flex-direction: column; gap: 4px; position: relative;">
                    <label style="font-size: 12px; font-weight: 600; color: #334155;">
                        ${escapeHtml(f.label)} ${f.reqd ? '<span style="color: #ef4444;">*</span>' : ''}
                    </label>
                    <div class="ct-customer-combo-wrap" style="position: relative;">
                        <input type="text" data-fieldname="${f.fieldname}" data-customer-input="1" autocomplete="off"
                            value="${escapeHtml(val)}" placeholder="Search Customer..."
                            style="width: 100%; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; box-sizing: border-box;">
                    </div>
                </div>
            `;
        }

        function createAssigneeFieldHtml(f) {
            return `
                <div class="ct-modal-field-item ct-assignee-field-item" data-search="${escapeHtml((f.label + ' assigned agents technicians').toLowerCase())}" style="display: flex; flex-direction: column; gap: 4px;">
                    <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px;">
                        <label style="font-size: 12px; font-weight: 600; color: #334155;">${escapeHtml(f.label)}</label>
                        <button type="button" class="ct-assignee-clear" style="display: none; padding: 0; background: none; border: none; color: #2563eb; font-size: 11px; font-weight: 600; cursor: pointer;">Clear all</button>
                    </div>
                    <div class="ct-assignee-box" style="display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-height: 40px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 6px; background-color: #ffffff; box-sizing: border-box; cursor: text;">
                        <input type="text" class="ct-assignee-input" autocomplete="off"
                            style="flex: 1; min-width: 140px; height: 28px; padding: 0 2px; border: none; outline: none; box-shadow: none; background: transparent; font-size: 13px; line-height: 24px;">
                    </div>
                    <div class="ct-assignee-note" style="display: none; font-size: 11px; line-height: 1.4;"></div>
                </div>
            `;
        }

        function createFieldHtml(f) {
            if (f.fieldname === 'customer') {
                return createCustomerFieldHtml(f);
            }
            if (f.fieldtype === 'Assignee') {
                return createAssigneeFieldHtml(f);
            }

            const val = doc[f.fieldname] !== undefined && doc[f.fieldname] !== null ? doc[f.fieldname] : '';
            const opts = optionsMap[f.fieldname] || [];
            const isReadOnly = f.read_only ? 'disabled' : '';

            let controlHtml = '';

            if (f.fieldtype === 'Select' || f.fieldtype === 'Link') {
                let optionsListHtml = `<option value="">-- Select ${f.label} --</option>`;
                let matchedVal = false;
                opts.forEach(opt => {
                    const isSelected = String(opt) === String(val) ? 'selected' : '';
                    if (isSelected) matchedVal = true;
                    optionsListHtml += `<option value="${escapeHtml(opt)}" ${isSelected}>${escapeHtml(opt)}</option>`;
                });
                if (val && !matchedVal) {
                    optionsListHtml += `<option value="${escapeHtml(val)}" selected>${escapeHtml(val)}</option>`;
                }

                controlHtml = `<select data-fieldname="${f.fieldname}" ${isReadOnly} style="width: 100%; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; background-color: ${f.read_only ? '#f8fafc' : '#ffffff'}; box-sizing: border-box;">
                    ${optionsListHtml}
                </select>`;
            } else if (f.fieldtype === 'Date') {
                controlHtml = `<input type="date" data-fieldname="${f.fieldname}" value="${escapeHtml(val)}" ${isReadOnly} style="width: 100%; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; background-color: ${f.read_only ? '#f8fafc' : '#ffffff'}; box-sizing: border-box;">`;
            } else if (f.fieldtype === 'Small Text' || f.fieldtype === 'Text' || f.fieldtype === 'Long Text') {
                controlHtml = `<textarea data-fieldname="${f.fieldname}" rows="2" ${isReadOnly} style="width: 100%; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; background-color: ${f.read_only ? '#f8fafc' : '#ffffff'}; box-sizing: border-box; resize: vertical;">${escapeHtml(val)}</textarea>`;
            } else if (f.fieldtype === 'Check') {
                const isChecked = val ? 'checked' : '';
                controlHtml = `<div style="display: flex; align-items: center; gap: 8px; height: 34px;">
                    <input type="checkbox" data-fieldname="${f.fieldname}" ${isChecked} ${isReadOnly} style="width: 16px; height: 16px; cursor: pointer;">
                    <span style="font-size: 12px; color: #475569;">Enable / Yes</span>
                </div>`;
            } else {
                controlHtml = `<input type="text" data-fieldname="${f.fieldname}" value="${escapeHtml(val)}" ${isReadOnly} style="width: 100%; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; background-color: ${f.read_only ? '#f8fafc' : '#ffffff'}; box-sizing: border-box;">`;
            }

            return `
                <div class="ct-modal-field-item" data-search="${escapeHtml((f.label + ' ' + f.fieldname).toLowerCase())}" style="display: flex; flex-direction: column; gap: 4px;">
                    <label style="font-size: 12px; font-weight: 600; color: #334155;">
                        ${escapeHtml(f.label)} ${f.reqd ? '<span style="color: #ef4444;">*</span>' : ''}
                    </label>
                    ${controlHtml}
                </div>
            `;
        }

        function createSectionHtml(title, icon, fieldList) {
            if (!fieldList.length) return '';
            const fieldsHtml = fieldList.map(createFieldHtml).join('');
            return `
                <div class="ct-modal-section" style="margin-bottom: 20px;">
                    <h4 style="margin: 0 0 12px 0; font-size: 14px; font-weight: 700; color: #1e293b; display: flex; align-items: center; gap: 6px; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px;">
                        <span>${icon}</span> ${title}
                    </h4>
                    <div class="ct-modal-grid" style="display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px;">
                        ${fieldsHtml}
                    </div>
                </div>
            `;
        }

        function createTableSectionHtml(f) {
            const childFields = (f.child_fields || []).filter(cf => cf.fieldname !== 'machine_name');

            let headersHtml = `<th style="padding: 8px 10px; width: 35px; text-align: center;">#</th>`;
            childFields.forEach(cf => {
                headersHtml += `<th style="padding: 8px 10px;">${escapeHtml(cf.label)}${cf.reqd ? ' <span style="color:#ef4444;">*</span>' : ''}</th>`;
            });
            headersHtml += `<th style="padding: 8px 10px; width: 45px; text-align: center;">Action</th>`;

            return `
                <div class="ct-modal-section ct-modal-table-section" data-fieldname="${f.fieldname}" style="margin-bottom: 24px; width: 100%;">
                    <div style="display: flex; align-items: center; justify-content: space-between; border-bottom: 2px solid #e2e8f0; padding-bottom: 8px; margin-bottom: 12px;">
                        <h4 style="margin: 0; font-size: 14px; font-weight: 700; color: #1e293b; display: flex; align-items: center; gap: 6px;">
                            <span>⚙️</span> ${escapeHtml(f.label)}
                        </h4>
                        <button type="button" class="ct-modal-add-row-btn" data-table="${f.fieldname}" style="padding: 5px 12px; font-size: 12px; font-weight: 600; background-color: #2563eb; color: #ffffff; border: none; border-radius: 6px; cursor: pointer;">
                            + Add Row
                        </button>
                    </div>
                    <div style="overflow-x: auto; border: 1px solid #cbd5e1; border-radius: 8px; background: #ffffff;">
                        <table class="ct-modal-grid-table" data-table="${f.fieldname}" style="width: 100%; border-collapse: collapse; min-width: 750px; font-size: 12px;">
                            <thead>
                                <tr style="background-color: #f8fafc; border-bottom: 1.5px solid #cbd5e1; text-align: left; color: #334155;">
                                    ${headersHtml}
                                </tr>
                            </thead>
                            <tbody class="ct-modal-table-tbody" data-table="${f.fieldname}">
                            </tbody>
                        </table>
                    </div>
                </div>
            `;
        }

        function renderTableRow(tbody, childFields, initialValues = {}) {
            const rowIndex = tbody.querySelectorAll('tr.ct-modal-table-row').length + 1;
            const tr = document.createElement('tr');
            tr.className = 'ct-modal-table-row';
            tr.style.borderBottom = '1px solid #e2e8f0';

            let cellsHtml = `<td class="ct-modal-row-num" style="padding: 6px 8px; text-align: center; font-weight: 600; color: #64748b;">${rowIndex}</td>`;

            childFields.forEach(cf => {
                const val = initialValues[cf.fieldname] !== undefined && initialValues[cf.fieldname] !== null ? initialValues[cf.fieldname] : '';
                let ctrlHtml = '';

                if (cf.fieldname === 'machine_type') {
                    let optsList = `<option value="" disabled ${!val ? 'selected' : ''}>Select Machine Type</option>`;
                    (cf.options || []).forEach(optObj => {
                        const optVal = typeof optObj === 'object' ? optObj.value : optObj;
                        const optLbl = typeof optObj === 'object' ? optObj.label : optObj;
                        const itemName = typeof optObj === 'object' ? (optObj.item_name || optObj.label) : optObj;
                        const brand = typeof optObj === 'object' ? (optObj.brand || '') : '';
                        const isSel = String(optVal) === String(val) ? 'selected' : '';
                        optsList += `<option value="${escapeHtml(optVal)}" data-item-name="${escapeHtml(itemName)}" data-brand="${escapeHtml(brand)}" ${isSel}>${escapeHtml(optLbl)}</option>`;
                    });
                    ctrlHtml = `<select data-cfname="${cf.fieldname}" style="width:100%; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 12px;">${optsList}</select>`;

                } else if (cf.fieldtype === 'Select' || cf.fieldtype === 'Link' || cf.fieldname === 'machine_problem' || cf.fieldname === 'machine_brand') {
                    let optsList = `<option value="" disabled ${!val ? 'selected' : ''}>Select ${escapeHtml(cf.label)}</option>`;
                    (cf.options || []).forEach(o => {
                        const optVal = typeof o === 'object' ? (o.value || o.name) : o;
                        const optLbl = typeof o === 'object' ? (o.label || o.name || o.value) : o;
                        const isSel = String(optVal) === String(val) ? 'selected' : '';
                        optsList += `<option value="${escapeHtml(optVal)}" ${isSel}>${escapeHtml(optLbl)}</option>`;
                    });
                    ctrlHtml = `<select data-cfname="${cf.fieldname}" style="width:100%; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 12px;">${optsList}</select>`;

                } else if (cf.fieldtype === 'Int' || cf.fieldname === 'machine_quantity') {
                    ctrlHtml = `<input type="number" data-cfname="${cf.fieldname}" min="1" value="${escapeHtml(val || '1')}" style="width:65px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 12px;">`;

                } else {
                    ctrlHtml = `<input type="text" data-cfname="${cf.fieldname}" value="${escapeHtml(val)}" style="width:100%; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 12px;">`;
                }

                cellsHtml += `<td style="padding: 6px 8px;">${ctrlHtml}</td>`;
            });

            cellsHtml += `<td style="padding: 6px 8px; text-align: center;">
                <button type="button" class="ct-modal-del-row-btn" style="background:none; border:none; color:#ef4444; cursor:pointer; font-size: 16px; font-weight: bold;" title="Remove Row">&times;</button>
            </td>`;

            tr.innerHTML = cellsHtml;
            tbody.appendChild(tr);

            const mtSelect = tr.querySelector('[data-cfname="machine_type"]');
            if (mtSelect) {
                mtSelect.onchange = () => {
                    const selOpt = mtSelect.options[mtSelect.selectedIndex];
                    if (selOpt) {
                        const itemName = selOpt.getAttribute('data-item-name');
                        const brand = selOpt.getAttribute('data-brand');
                        const nameInput = tr.querySelector('[data-cfname="machine_name"]');
                        if (nameInput && itemName) nameInput.value = itemName;
                        const brandCtrl = tr.querySelector('[data-cfname="machine_brand"]');
                        if (brandCtrl && brand) brandCtrl.value = brand;
                    }
                };
            }

            const delBtn = tr.querySelector('.ct-modal-del-row-btn');
            if (delBtn) {
                delBtn.onclick = () => {
                    tr.remove();
                    updateModalTableIndices(tbody);
                };
            }

            updateModalTableIndices(tbody);
        }

        function updateModalTableIndices(tbody) {
            const rows = tbody.querySelectorAll('tr.ct-modal-table-row');
            rows.forEach((tr, idx) => {
                const numTd = tr.querySelector('.ct-modal-row-num');
                if (numTd) numTd.textContent = idx + 1;
            });
        }

        let tablesHtml = '';
        tableGroup.forEach(tf => {
            tablesHtml += createTableSectionHtml(tf);
        });

        bodyEl.innerHTML = `
            ${createSectionHtml('Core Ticket Fields', '📌', coreGroup)}
            ${createSectionHtml('Ticket Information (Template: Default)', '🛠️', templateGroup)}
            ${tablesHtml}
        `;

        // Wire up the customer search combo + Customer Details card
        initCustomerField(bodyEl, doc, optionsMap.customer || []);

        // Wire up the Assignee multi-select
        const assigneeField = assignment ? initAssigneeField(bodyEl, assignment) : null;

        // The Assignee list follows the Branch: that branch's technicians + its
        // Chief Technician(s). The core team is auto-assigned, never offered.
        const branchSelect = bodyEl.querySelector('[data-fieldname="custom_branch"]');
        if (assigneeField && branchSelect) {
            let branchRequest = 0;
            const originalBranch = doc.custom_branch || '';
            const applyBranch = async () => {
                const branch = branchSelect.value;
                const requestId = ++branchRequest;
                if (!branch || branch === originalBranch) {
                    assigneeField.restore();
                    assigneeField.setAllowed(null);
                    return;
                }
                try {
                    const resp = await fetch(`/api/method/vin_chakra.api.get_branch_agents?branch=${encodeURIComponent(branch)}`, {
                        cache: 'no-store',
                        headers: { 'X-Frappe-CSRF-Token': getCsrfToken() }
                    });
                    const res = await resp.json();
                    // Ignore a slower answer for a Branch that was changed again
                    if (requestId !== branchRequest) return;
                    assigneeField.setAllowed(Array.isArray(res.message) ? res.message : null);
                } catch (e) {
                    if (requestId === branchRequest) assigneeField.setAllowed(null);
                }

                // Chips: the branch's Chief Technician(s) + core team, as the server will assign on save
                try {
                    const resp2 = await fetch(`/api/method/vin_chakra.api.get_branch_assignee_preview?branch=${encodeURIComponent(branch)}`, {
                        cache: 'no-store',
                        headers: { 'X-Frappe-CSRF-Token': getCsrfToken() }
                    });
                    const res2 = await resp2.json();
                    if (requestId !== branchRequest) return;
                    if (res2.message) assigneeField.preview(res2.message.chiefs, res2.message.keep);
                } catch (e) { /* the server still enforces the assignees on save */ }
            };
            branchSelect.addEventListener('change', applyBranch);
            applyBranch();
        }

        // Initialize table rows with doc existing data
        tableGroup.forEach(tf => {
            const tbody = bodyEl.querySelector(`tbody.ct-modal-table-tbody[data-table="${tf.fieldname}"]`);
            const addBtn = bodyEl.querySelector(`.ct-modal-add-row-btn[data-table="${tf.fieldname}"]`);
            const childFields = (tf.child_fields || []).filter(cf => cf.fieldname !== 'machine_name');

            if (tbody) {
                const existingRows = doc[tf.fieldname] || [];
                if (existingRows.length > 0) {
                    existingRows.forEach(rowVal => {
                        renderTableRow(tbody, childFields, rowVal);
                    });
                } else {
                    renderTableRow(tbody, childFields, {});
                }

                if (addBtn) {
                    addBtn.onclick = () => {
                        renderTableRow(tbody, childFields, {});
                    };
                }
            }
        });

        // Search live filter
        const searchInput = document.getElementById('ct-modal-search-input');
        if (searchInput) {
            searchInput.oninput = (e) => {
                const query = e.target.value.toLowerCase().trim();
                const fieldItems = bodyEl.querySelectorAll('.ct-modal-field-item');
                fieldItems.forEach(item => {
                    const searchData = item.getAttribute('data-search') || '';
                    if (!query || searchData.includes(query)) {
                        item.style.display = 'flex';
                    } else {
                        item.style.display = 'none';
                    }
                });
            };
        }

        // Save button handler
        const saveBtn = document.getElementById('ct-modal-save-btn');
        saveBtn.onclick = async () => {
            // Assignee checks run first, so backing out sends nothing
            const assigneeChanges = assigneeField ? assigneeField.getChanges() : { assign: [], unassign: [] };
            if (assigneeField) {
                const problem = assigneeField.validate();
                if (problem) {
                    alert(`Error: ${problem}`);
                    return;
                }
                if (assigneeField.removesEveryone() && !confirm('This will remove every assignee and leave the ticket unassigned. Continue?')) {
                    return;
                }
            }
            const assigneesChanged = assigneeChanges.assign.length > 0 || assigneeChanges.unassign.length > 0;

            saveBtn.disabled = true;
            saveBtn.innerHTML = `⏳ Saving...`;
            saveBtn.style.opacity = '0.7';

            const updatedValues = {};
            const inputs = bodyEl.querySelectorAll('[data-fieldname]');
            inputs.forEach(input => {
                const fn = input.getAttribute('data-fieldname');
                if (!input.disabled) {
                    if (input.type === 'checkbox') {
                        updatedValues[fn] = input.checked ? 1 : 0;
                    } else if (fn === 'customer' && input.hasAttribute('data-customer-input')) {
                        // The combo displays the customer name/label, but the
                        // canonical Customer document name lives in dataset.value.
                        updatedValues[fn] = input.dataset.value || input.value;
                    } else {
                        updatedValues[fn] = input.value;
                    }
                }
            });

            // Collect child table inputs
            tableGroup.forEach(tf => {
                const tableEl = bodyEl.querySelector(`table[data-table="${tf.fieldname}"]`);
                if (tableEl) {
                    const rowsData = [];
                    const trs = tableEl.querySelectorAll('tbody tr.ct-modal-table-row');
                    trs.forEach(tr => {
                        const rowObj = {};
                        tr.querySelectorAll('[data-cfname]').forEach(ctrl => {
                            const cf = ctrl.getAttribute('data-cfname');
                            if (cf) {
                                rowObj[cf] = ctrl.value ? ctrl.value.trim() : '';
                                if (cf === 'machine_type' && ctrl.options && ctrl.selectedIndex >= 0) {
                                    const selectedOpt = ctrl.options[ctrl.selectedIndex];
                                    rowObj['machine_name'] = selectedOpt?.dataset?.itemName || selectedOpt?.textContent || rowObj[cf];
                                }
                            }
                        });
                        if (rowObj.machine_quantity) {
                            rowObj.machine_quantity = parseInt(rowObj.machine_quantity, 10) || 1;
                        }
                        if (Object.keys(rowObj).length > 0) {
                            rowsData.push(rowObj);
                        }
                    });
                    updatedValues[tf.fieldname] = rowsData;
                }
            });

            // Assignee changes ride along in the same request, so fields and assignees save
            // (or fail) together
            const payload = { ticket_name: ticketData.ticket_name, values: updatedValues };
            if (assigneesChanged) {
                payload.assign = assigneeChanges.assign;
                payload.unassign = assigneeChanges.unassign;
            }

            try {
                const resp = await fetch('/api/method/vin_chakra.api.update_ticket_info', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Frappe-CSRF-Token': getCsrfToken()
                    },
                    body: JSON.stringify(payload)
                });

                const res = await resp.json();
                if (res.message && res.message.status === "success") {
                    saveBtn.innerHTML = `✅ Saved!`;
                    saveBtn.style.backgroundColor = '#16a34a';

                    showToast(assigneesChanged
                        ? 'Ticket Info and assignees updated successfully! Reloading...'
                        : 'Ticket Info updated successfully! Reloading...');

                    setTimeout(() => {
                        window.location.reload();
                    }, 600);
                } else {
                    const err = getErrorMessage(res, "Failed to update ticket");
                    alert(`Error: ${err}`);
                    saveBtn.disabled = false;
                    saveBtn.innerHTML = `💾 Save Changes`;
                    saveBtn.style.opacity = '1';
                }
            } catch (err) {
                alert(`Error saving changes: ${err.message}`);
                saveBtn.disabled = false;
                saveBtn.innerHTML = `💾 Save Changes`;
                saveBtn.style.opacity = '1';
            }
        };
    }

    // frappe.throw() text arrives in _server_messages; `exception` is the raw "module.Error: text"
    function getErrorMessage(res, fallback) {
        try {
            const messages = JSON.parse(res._server_messages || '[]')
                .map(m => JSON.parse(m).message)
                .filter(Boolean)
                .map(m => m.replace(/^Error:\s*/, ''));  // the alert adds its own "Error:"
            if (messages.length) {
                return new DOMParser().parseFromString(messages.join('\n'), 'text/html').body.textContent;
            }
        } catch (e) { /* fall back to the raw fields */ }
        return (res.message && res.message.message) || res.exception || fallback;
    }

    function escapeHtml(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function showToast(msg) {
        const toast = document.createElement('div');
        toast.innerText = msg;
        Object.assign(toast.style, {
            position: 'fixed',
            bottom: '24px',
            right: '24px',
            backgroundColor: '#15803d',
            color: '#ffffff',
            padding: '12px 20px',
            borderRadius: '8px',
            fontWeight: '600',
            fontSize: '13px',
            zIndex: '100001',
            boxShadow: '0 10px 15px -3px rgba(0, 0, 0, 0.1)'
        });
        document.body.appendChild(toast);
        setTimeout(() => toast.remove(), 3000);
    }

    document.addEventListener("DOMContentLoaded", () => {
        setInterval(injectTicketInfoButton, 1000);
    });
})();