(function () {
    const API = "vin_chakra.sales_api";
    const HRMS_URL = "/hrms/home"; // change if your HRMS page URL is different

    let current_state = "OUT"; // "IN" = checked in, "OUT" = not checked in

    function is_home() {
        const p = window.location.pathname.replace(/\/+$/, "");
        return ["", "/desk", "/app", "/desk/home", "/app/home"].includes(p);
    }

    function call(method, args) {
        return frappe.call({ method: `${API}.${method}`, args: args || {} }).then((r) => r.message || {});
    }

    // ---------- Toggle button: Day Check-in <-> Day Check-out ----------
    function update_toggle_button() {
        const $b = $("#btn-day-toggle");
        if (!$b.length) return;
        if (current_state === "IN") {
            $b.text(__("Day Check-out")).removeClass("btn-primary").addClass("btn-danger");
        } else {
            $b.text(__("Day Check-in")).removeClass("btn-danger").addClass("btn-primary");
        }
        position_bar(); // width changed, so re-place the buttons
    }

    function refresh_state() {
        return call("sales_day_attendance_status").then((s) => {
            if (s.status !== "success") return;
            current_state = s.state === "IN" ? "IN" : "OUT";
            update_toggle_button();
        });
    }

    function submit(log_type, dialog, extra) {
        dialog.get_primary_btn().prop("disabled", true);
        call("sales_mark_day_attendance", Object.assign({ log_type }, extra || {}))
            .then((r) => {
                dialog.hide();
                frappe.show_alert({
                    message: r.message || __("Done"),
                    indicator: r.status === "success" ? "green" : "red",
                });
                refresh_state();
            })
            .catch(() => {
                dialog.get_primary_btn().prop("disabled", false);
            });
    }

    // ---------- Day Check-in: Fetch Geolocation -> map + lat/long -> Check-in ----------
    function day_check_in() {
        let coords = null;

        const d = new frappe.ui.Dialog({
            title: __("Day Check-in"),
            fields: [
                {
                    fieldtype: "Button",
                    fieldname: "fetch_geo",
                    label: __("Fetch Geolocation"),
                    click: () => fetch_location(),
                },
                { fieldtype: "Geolocation", fieldname: "geo_map", label: __("Geolocation") },
                { fieldtype: "Section Break" },
                { fieldtype: "Data", fieldname: "latitude", label: __("Latitude"), read_only: 1 },
                { fieldtype: "Column Break" },
                { fieldtype: "Data", fieldname: "longitude", label: __("Longitude"), read_only: 1 },
                { fieldtype: "Column Break" },
                { fieldtype: "Data", fieldname: "accuracy", label: __("Accuracy (m)"), read_only: 1 },
            ],
            primary_action_label: __("Check-in"),
            primary_action: () => {
                if (!coords) {
                    frappe.msgprint(__("Please click Fetch Geolocation first."));
                    return;
                }
                submit("IN", d, coords);
            },
        });
        d.show();
        d.get_primary_btn().prop("disabled", true); // enabled only after location is fetched

        function draw_map() {
            const geojson = {
                type: "FeatureCollection",
                features: [
                    {
                        type: "Feature",
                        properties: { point_type: "circle", radius: Math.max(Math.round(coords.accuracy), 1) },
                        geometry: { type: "Point", coordinates: [coords.longitude, coords.latitude] },
                    },
                ],
            };
            try {
                d.set_value("geo_map", JSON.stringify(geojson));
                setTimeout(() => {
                    const map = d.fields_dict.geo_map.map;
                    if (map) {
                        map.invalidateSize();
                        map.setView([coords.latitude, coords.longitude], 16);
                    }
                }, 300);
            } catch (e) {
                console.warn("Map could not be drawn", e);
            }
        }

        function fetch_location() {
            if (!navigator.geolocation) {
                frappe.msgprint(__("Geolocation is not supported by this browser."));
                return;
            }
            const $btn = d.fields_dict.fetch_geo.$input;
            $btn.prop("disabled", true).text(__("Fetching..."));

            navigator.geolocation.getCurrentPosition(
                (pos) => {
                    coords = {
                        latitude: pos.coords.latitude,
                        longitude: pos.coords.longitude,
                        accuracy: pos.coords.accuracy,
                    };

                    d.set_value("latitude", coords.latitude.toFixed(6));
                    d.set_value("longitude", coords.longitude.toFixed(6));
                    d.set_value("accuracy", Math.round(coords.accuracy));
                    draw_map();

                    $btn.prop("disabled", false).text(__("Fetch Geolocation"));
                    d.get_primary_btn().prop("disabled", false);
                },
                (err) => {
                    $btn.prop("disabled", false).text(__("Fetch Geolocation"));
                    frappe.msgprint(__("Could not get location") + ": " + frappe.utils.escape_html(err.message));
                },
                { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
            );
        }
    }

    // ---------- Day Check-out: confirmation popup ----------
    function day_check_out() {
        const d = new frappe.ui.Dialog({
            title: __("Day Check-out"),
            fields: [{ fieldtype: "HTML", fieldname: "msg" }],
            primary_action_label: __("Confirm Check-out"),
            primary_action: () => submit("OUT", d),
        });
        d.fields_dict.msg.$wrapper.html(`<p>${__("Do you want to end your day and check out?")}</p>`);
        d.show();
    }

    function on_toggle_click() {
        // always re-check with the server first, in case the state changed in another tab/device
        call("sales_day_attendance_status").then((s) => {
            if (s.status === "success") {
                current_state = s.state === "IN" ? "IN" : "OUT";
                update_toggle_button();
            }
            if (current_state === "IN") day_check_out();
            else day_check_in();
        });
    }

    // ---------- Two buttons, right next to the search box ----------
    function find_search_box() {
        // find the visible element that contains the "Ctrl+K" hint, then climb to the search pill
        let found = null;
        $("body *:visible").each(function () {
            if (this.children.length) return; // leaf nodes only
            const t = (this.textContent || "").trim();
            if (t === "Ctrl+K" || t === "Ctrl + K" || t === "⌘K") {
                found = this;
                return false;
            }
        });
        if (!found) {
            // fallback: any visible input with Search placeholder
            const $i = $("input[placeholder*='Search']:visible").filter(function () {
                return this.getBoundingClientRect().width >= 150;
            }).first();
            if (!$i.length) return null;
            found = $i[0];
        }

        // climb up to the pill (rounded box ~150-500px wide, under 80px tall)
        let el = found;
        let best = null;
        for (let i = 0; i < 6 && el; i++, el = el.parentElement) {
            const r = el.getBoundingClientRect();
            if (r.width >= 150 && r.width < 500 && r.height >= 20 && r.height < 80) {
                best = el;
            }
        }
        return best;
    }

    function remove_buttons() {
        $(".sales-checkin-btn").remove();
        $("#sales-checkin-actions, #sales-checkin-bar").remove(); // old wrapper versions
    }

    function position_bar() {
        const box = find_search_box();
        const $btns = $(".sales-checkin-btn");
        if (!$btns.length) return false;

        if (!box) {
            $btns.css("visibility", "hidden"); // never show in a wrong place
            return false;
        }

        const r = box.getBoundingClientRect();
        let left = r.right + 12;
        $btns.each(function () {
            const $b = $(this);
            $b.css({
                left: left + "px",
                top: r.top + (r.height - $b.outerHeight()) / 2 + "px",
                visibility: "visible",
            });
            left += $b.outerWidth() + 8;
        });
        return true;
    }

    function inject_style() {
        if (document.getElementById("sales-checkin-style")) return;
        $(`<style id="sales-checkin-style">
       .sales-checkin-btn { position: fixed; z-index: 2000; box-shadow: none; visibility: hidden; display: inline-block; }
        </style>`).appendTo("head");
    }

    // normal button (used for Day Check-in / Check-out)
    function make_button(id, label, cls, handler) {
        return $(`<button id="${id}" class="btn btn-sm ${cls} sales-checkin-btn">${label}</button>`)
            .on("click", handler)
            .appendTo("body");
    }

    // HRMS button: plain button, redirects to HRMS page
    function make_link_button(id, label, cls, href) {
        return $(`<button id="${id}" type="button" class="btn btn-sm ${cls} sales-checkin-btn">${label}</button>`)
            .appendTo("body");
    }

    function render_bar() {
        inject_style();
        remove_buttons();

        make_link_button("btn-hrms", __("HRMS"), "btn-default", HRMS_URL);
        make_button("btn-day-toggle", __("Day Check-in"), "btn-primary", on_toggle_click);

        position_bar();
        $(window).off("resize.salescheckin").on("resize.salescheckin", position_bar);
        refresh_state();
    }

    // Runs every second: shows buttons on desk home for Sales Person, removes elsewhere
    function sync() {
        try {
            // condition 1: desk home page only
            if (!is_home()) return remove_buttons();

            // condition 2: Sales Person only (server decides, asked once)
            if (window.__sales_allowed === undefined) {
                if (window.__sales_allowed_loading) return;
                window.__sales_allowed_loading = true;
                call("get_sales_person_checkin_access").then(
                    (r) => {
                        window.__sales_allowed = !!r.allowed;
                        window.__sales_allowed_loading = false;
                    },
                    () => {
                        window.__sales_allowed_loading = false;
                    }
                );
                return;
            }

            if (!window.__sales_allowed) return remove_buttons();

            if (!$(".sales-checkin-btn").length) render_bar();
            else position_bar(); // keeps them next to the search box if layout shifts
        } catch (e) {
            console.error("sales_checkin error:", e);
        }
    }

    document.addEventListener(
        "click",
        function (e) {
            const btn = document.querySelector("#btn-hrms");
            if (!btn) return;
            const r = btn.getBoundingClientRect();
            const inside =
                e.clientX >= r.left && e.clientX <= r.right &&
                e.clientY >= r.top && e.clientY <= r.bottom;
            if (!inside) return;
            e.preventDefault();
            e.stopPropagation();
            window.location.assign(HRMS_URL);
        },
        true
    );

    $(document).ready(() => {
        if (frappe.session.user === "Guest") return;
        window.__sales_sync = sync; // for debugging from the browser console
        setInterval(sync, 1000);
    });
})();