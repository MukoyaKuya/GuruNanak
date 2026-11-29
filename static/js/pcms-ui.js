window.showAccessDenied = function(message, title) {
    const modal = document.getElementById('access-denied-modal');
    const titleEl = document.getElementById('access-denied-title');
    const msgEl = document.getElementById('access-denied-message');
    if (titleEl) titleEl.textContent = title || 'Access Restricted';
    if (msgEl) {
        msgEl.textContent = message || 'You do not have the required clinical or administrative permissions to perform this action.';
    }
    if (modal) modal.classList.remove('hidden');
    if (window.lucide) {
        lucide.createIcons();
    }
};

document.addEventListener('DOMContentLoaded', () => {
    if (window.lucide) {
        lucide.createIcons();
    }
    // Sync active theme swatch UI on load
    const currentTheme = document.documentElement.getAttribute('data-theme') || 'blue';
    syncThemeSwatches(currentTheme);

    // Auto-dismiss flash messages after 6000ms
    document.querySelectorAll('[data-flash-message="true"]').forEach(function(flashEl) {
        setTimeout(function() {
            flashEl.classList.add('hidden');
        }, 6000);
    });
});

function syncThemeSwatches(theme) {
    const labelMap = {
        blue: 'Blue',
        emerald: 'Emerald',
        crimson: 'Crimson',
        purple: 'Purple',
        amber: 'Amber',
        teal: 'Teal',
        white: 'White',
        black: 'Black',
    };
    const activeLabel = document.getElementById('active-theme-name');
    if (activeLabel) activeLabel.textContent = labelMap[theme] || theme;
    document.querySelectorAll('[data-theme-swatch]').forEach(function(btn) {
        const isSelected = btn.getAttribute('data-theme-swatch') === theme;
        btn.classList.toggle('theme-swatch-active', isSelected);
        btn.setAttribute('aria-pressed', String(isSelected));
    });
}

function applyUiTheme(theme) {
    const valid = ['blue', 'emerald', 'crimson', 'purple', 'amber', 'teal', 'white', 'black'];
    const chosen = valid.includes(theme) ? theme : 'blue';
    document.documentElement.setAttribute('data-theme', chosen);
    try {
        localStorage.setItem('gnh-ui-theme', chosen);
    } catch (e) {}
    syncThemeSwatches(chosen);
}

// CSP-safe universal event delegation (sidebar, flash dismiss, confirm, auto-submit, copy, print/close, modals)
(function() {
    function setSidebarOpen(open) {
        const sidebar = document.getElementById('mobile-sidebar');
        const backdrop = document.getElementById('mobile-sidebar-backdrop');
        const iconOpen = document.querySelector('[data-sidebar-icon-open]');
        const iconClose = document.querySelector('[data-sidebar-icon-close]');
        if (sidebar) {
            sidebar.classList.toggle('-translate-x-full', !open);
            sidebar.classList.toggle('translate-x-0', open);
        }
        if (backdrop) {
            backdrop.classList.toggle('hidden', !open);
        }
        if (iconOpen) iconOpen.classList.toggle('hidden', open);
        if (iconClose) iconClose.classList.toggle('hidden', !open);
        if (window.lucide) lucide.createIcons();
    }

    function closeModalEl(modal) {
        if (modal) modal.classList.add('hidden');
    }

    document.addEventListener('click', function(evt) {
        const target = evt.target;
        if (!(target instanceof Element)) return;

        const themeToggle = target.closest('[data-theme-palette-toggle="true"]');
        if (themeToggle) {
            const panel = document.getElementById('theme-palette-panel');
            if (panel) {
                const willOpen = panel.classList.contains('hidden');
                panel.classList.toggle('hidden', !willOpen);
                themeToggle.setAttribute('aria-expanded', String(willOpen));
            }
            return;
        }

        const themeSwatch = target.closest('[data-theme-swatch]');
        if (themeSwatch) {
            applyUiTheme(themeSwatch.getAttribute('data-theme-swatch') || 'blue');
            return;
        }

        if (target.closest('[data-sidebar-toggle="true"]')) {
            const sidebar = document.getElementById('mobile-sidebar');
            const isClosed = !sidebar || sidebar.classList.contains('-translate-x-full');
            setSidebarOpen(isClosed);
            return;
        }

        if (target.closest('[data-sidebar-close="true"]')) {
            setSidebarOpen(false);
            return;
        }

        const dismissFlash = target.closest('[data-dismiss-flash="true"]');
        if (dismissFlash) {
            const flash = dismissFlash.closest('[data-flash-message="true"]');
            if (flash) flash.classList.add('hidden');
            return;
        }

        const openModalTrigger = target.closest('[data-open-modal]');
        if (openModalTrigger) {
            const sel = openModalTrigger.getAttribute('data-open-modal');
            const modal = sel ? document.querySelector(sel) : null;
            if (modal) {
                modal.classList.remove('hidden');
                if (window.lucide) lucide.createIcons();
            }
            return;
        }

        const closeModalTrigger = target.closest('[data-close-modal]');
        if (closeModalTrigger) {
            const sel = closeModalTrigger.getAttribute('data-close-modal');
            const modal = sel ? document.querySelector(sel) : closeModalTrigger.closest('[data-modal-root="true"]');
            closeModalEl(modal);
            return;
        }

        if (target.matches('[data-modal-root="true"]')) {
            closeModalEl(target);
            return;
        }

        const triggerClick = target.closest('[data-trigger-click]');
        if (triggerClick) {
            const sel = triggerClick.getAttribute('data-trigger-click');
            const el = sel ? document.querySelector(sel) : null;
            if (el && typeof el.click === 'function') el.click();
            return;
        }

        if (target.closest('[data-print-page="true"]')) {
            window.print();
            return;
        }

        if (target.closest('[data-close-window="true"]')) {
            window.close();
            return;
        }

        const copyBtn = target.closest('[data-copy-target], [data-copy-text]');
        if (copyBtn) {
            let textToCopy = copyBtn.getAttribute('data-copy-text');
            if (textToCopy === null) {
                const targetSel = copyBtn.getAttribute('data-copy-target');
                const srcEl = targetSel ? document.querySelector(targetSel) : null;
                textToCopy = srcEl ? srcEl.textContent.trim() : '';
            }
            if (navigator.clipboard && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(function() {
                    const labelEl = copyBtn.querySelector('[data-copy-label]') || copyBtn.querySelector('span');
                    if (labelEl) {
                        if (!labelEl.dataset.originalLabel) {
                            labelEl.dataset.originalLabel = labelEl.textContent;
                        }
                        labelEl.textContent = copyBtn.getAttribute('data-copied-label') || 'Copied!';
                        setTimeout(function() {
                            labelEl.textContent = labelEl.dataset.originalLabel || 'Copy';
                        }, 2000);
                    }
                }).catch(function() {});
            }
            return;
        }

        const confirmTrigger = target.closest('button[data-confirm], a[data-confirm], input[data-confirm]');
        if (confirmTrigger) {
            const msg = confirmTrigger.getAttribute('data-confirm') || 'Are you sure?';
            if (!window.confirm(msg)) {
                evt.preventDefault();
                evt.stopImmediatePropagation();
            }
        }
    });

    document.addEventListener('submit', function(evt) {
        const form = evt.target;
        if (!(form instanceof HTMLFormElement)) return;
        const msg = form.getAttribute('data-confirm');
        if (msg && !window.confirm(msg)) {
            evt.preventDefault();
        }
    });

    document.addEventListener('change', function(evt) {
        const target = evt.target;
        if (!(target instanceof Element)) return;
        const pageSelect = target.closest('select[data-page-select="true"]');
        if (pageSelect && pageSelect.value) {
            const url = pageSelect.value;
            const htmxTarget = pageSelect.getAttribute('data-htmx-target');
            if (htmxTarget && window.htmx) {
                window.htmx.ajax('GET', url, { target: htmxTarget, swap: 'innerHTML' });
                if (window.history && window.history.pushState) {
                    window.history.pushState({}, '', url);
                }
            } else {
                window.location.href = url;
            }
            return;
        }
        const autoSubmitEl = target.closest('[data-auto-submit="true"]');
        if (autoSubmitEl && autoSubmitEl.form) {
            autoSubmitEl.form.submit();
        }
    });

    document.addEventListener('keydown', function(evt) {
        if (evt.key === 'Escape') {
            document.querySelectorAll('[data-modal-root="true"]:not(.hidden)').forEach(closeModalEl);
        }
    });
})();

// CSP-safe event delegation for navbar dropdowns & notification modal (works across HTMX polling swaps)
(function() {
    function closeNotificationDropdown() {
        const dd = document.getElementById('notification-dropdown');
        const btn = document.getElementById('notification-bell-btn');
        if (dd) dd.classList.add('hidden');
        if (btn) btn.setAttribute('aria-expanded', 'false');
        window._pcms_notif_dropdown_open = false;
    }
    function closeUserMenu() {
        const menu = document.getElementById('user-profile-menu');
        const btn = document.getElementById('user-menu-btn');
        if (menu) menu.classList.add('hidden');
        if (btn) btn.setAttribute('aria-expanded', 'false');
    }
    function closeNotificationModal() {
        const modal = document.getElementById('notification-modal');
        if (modal) modal.classList.add('hidden');
        window._pcms_notif_modal_open = false;
    }

    document.addEventListener('click', function(evt) {
        const target = evt.target;
        if (!(target instanceof Element)) return;

        const notifToggle = target.closest('[data-notif-toggle="true"]');
        if (notifToggle) {
            evt.stopPropagation();
            closeUserMenu();
            const dd = document.getElementById('notification-dropdown');
            if (dd) {
                const willOpen = dd.classList.contains('hidden');
                dd.classList.toggle('hidden', !willOpen);
                notifToggle.setAttribute('aria-expanded', String(willOpen));
                window._pcms_notif_dropdown_open = willOpen;
                if (willOpen && window.lucide) lucide.createIcons();
            }
            return;
        }

        const userToggle = target.closest('[data-user-menu-toggle="true"]');
        if (userToggle) {
            evt.stopPropagation();
            closeNotificationDropdown();
            const menu = document.getElementById('user-profile-menu');
            if (menu) {
                const willOpen = menu.classList.contains('hidden');
                menu.classList.toggle('hidden', !willOpen);
                userToggle.setAttribute('aria-expanded', String(willOpen));
                if (willOpen && window.lucide) lucide.createIcons();
            }
            return;
        }

        const notifItem = target.closest('[data-notif-item="true"]');
        if (notifItem) {
            const id = notifItem.getAttribute('data-notif-id') || '';
            const title = notifItem.getAttribute('data-notif-title') || '';
            const message = notifItem.getAttribute('data-notif-message') || '';
            const time = notifItem.getAttribute('data-notif-time') || '';
            const type = notifItem.getAttribute('data-notif-type') || 'Clinical Notification';
            const link = (notifItem.getAttribute('data-notif-link') || '').trim();
            const container = document.getElementById('notification-bell-container');
            const csrf = container ? (container.getAttribute('data-csrf-token') || '') : '';

            closeNotificationDropdown();
            const modal = document.getElementById('notification-modal');
            if (modal) {
                const elTitle = document.getElementById('notif-modal-title');
                const elTime = document.getElementById('notif-modal-time');
                const elType = document.getElementById('notif-modal-type');
                const elMsg = document.getElementById('notif-modal-message');
                const elDel = document.getElementById('notif-modal-delete-btn');
                const elLink = document.getElementById('notif-modal-link');
                if (elTitle) elTitle.textContent = title;
                if (elTime) elTime.textContent = time;
                if (elType) elType.textContent = type;
                if (elMsg) elMsg.textContent = message;
                if (elDel) elDel.setAttribute('data-notif-id', id);
                if (elLink) {
                    if (link.startsWith('/') && !link.startsWith('//')) {
                        elLink.setAttribute('href', link);
                        elLink.classList.remove('hidden');
                    } else {
                        elLink.setAttribute('href', '#');
                        elLink.classList.add('hidden');
                    }
                }
                modal.classList.remove('hidden');
                window._pcms_notif_modal_open = true;
                if (window.lucide) lucide.createIcons();
            }
            if (id) {
                fetch('/notifications/' + id + '/read/', {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrf,
                        'X-Requested-With': 'XMLHttpRequest'
                    }
                }).catch(() => {});
            }
            return;
        }

        if (target.closest('[data-notif-modal-close="true"]')) {
            closeNotificationModal();
            return;
        }

        const delBtn = target.closest('[data-notif-delete="true"]');
        if (delBtn) {
            const id = delBtn.getAttribute('data-notif-id') || '';
            const container = document.getElementById('notification-bell-container');
            const csrf = container ? (container.getAttribute('data-csrf-token') || '') : '';
            if (id) {
                fetch('/notifications/' + id + '/delete/', {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrf,
                        'X-Requested-With': 'XMLHttpRequest'
                    }
                }).then(() => {
                    closeNotificationModal();
                    if (window.htmx) htmx.trigger('#notification-bell-container', 'refresh');
                }).catch(() => {
                    closeNotificationModal();
                });
            }
            return;
        }

        // Click outside closes open dropdowns
        if (!target.closest('#notification-bell-container')) {
            closeNotificationDropdown();
        }
        if (!target.closest('#user-menu-container')) {
            closeUserMenu();
        }
    });

    document.addEventListener('keydown', function(evt) {
        if (evt.key === 'Escape') {
            closeNotificationDropdown();
            closeUserMenu();
            closeNotificationModal();
        }
    });

    // CSP-safe live polling + instant tab-focus refresh for the notification bell
    function refreshNotificationBell() {
        if (document.visibilityState !== 'visible') return;
        if (window._pcms_notif_modal_open || window._pcms_notif_dropdown_open) return;
        const bell = document.getElementById('notification-bell-container');
        if (bell && window.htmx) {
            window.htmx.trigger(bell, 'refresh');
        }
    }
    setInterval(refreshNotificationBell, 5000);
    document.addEventListener('visibilitychange', function() {
        if (document.visibilityState === 'visible') refreshNotificationBell();
    });
    window.addEventListener('focus', refreshNotificationBell);
})();

document.body.addEventListener('htmx:afterSwap', function() {
    if (window.lucide) {
        lucide.createIcons();
    }
});

document.body.addEventListener('htmx:beforeSwap', function(evt) {
    // Guard: If an HTMX response contains the full login page HTML or DOCTYPE, prevent swapping into a partial widget
    if (evt.detail.xhr && evt.detail.xhr.responseText) {
        const text = evt.detail.xhr.responseText;
        if (text.includes('action="/accounts/login/"') || text.includes('id_password') || text.includes('<!DOCTYPE html>')) {
            if (evt.detail.target && evt.detail.target.tagName !== 'BODY') {
                evt.detail.shouldSwap = false;
                window.location.href = '/accounts/login/';
            }
        }
    }
});

document.body.addEventListener('htmx:responseError', function(evt) {
    if (evt.detail.xhr.status === 403) {
        window.showAccessDenied('You do not have the required permissions to perform this action.');
    } else if (evt.detail.xhr.status === 401) {
        window.location.href = '/accounts/login/';
    }
});
