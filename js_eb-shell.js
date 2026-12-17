/* ==========================================================================
   EB shell behaviour — vanilla JS, no jQuery/Flowbite dependency.
   Sidebar drag-resize, mobile drawer, profile dropdown, document title.
   Busted via resource.xml key "eb-hash.js" — bump it on every edit.
   ========================================================================== */
(function () {
	'use strict';

	var SIDEBAR_MIN = 190;
	var SIDEBAR_MAX = 340;

	/* Sidebar drag-resize (desktop) */

	var resizer = document.getElementById('ebSidebarResizer');
	var resizing = false;

	function setSidebarWidth(width) {
		var clamped = Math.max(SIDEBAR_MIN, Math.min(SIDEBAR_MAX, width));
		document.documentElement.style.setProperty('--eb-sidebar', clamped + 'px');
	}

	if (resizer) {
		resizer.addEventListener('mousedown', function () {
			resizing = true;
			document.body.classList.add('resizing');
		});

		window.addEventListener('mousemove', function (event) {
			if (!resizing) return;
			setSidebarWidth(event.clientX);
		});

		window.addEventListener('mouseup', function () {
			if (!resizing) return;
			resizing = false;
			document.body.classList.remove('resizing');
		});

		resizer.addEventListener('touchstart', function () {
			resizing = true;
			document.body.classList.add('resizing');
		}, { passive: true });

		window.addEventListener('touchmove', function (event) {
			if (!resizing) return;
			setSidebarWidth(event.touches[0].clientX);
		}, { passive: true });

		window.addEventListener('touchend', function () {
			if (!resizing) return;
			resizing = false;
			document.body.classList.remove('resizing');
		});
	}

	/* Profile dropdown */

	var profileButton = document.getElementById('ebProfileButton');
	var profileDropdown = document.getElementById('ebProfileDropdown');

	function closeProfileDropdown() {
		if (!profileDropdown) return;
		profileDropdown.classList.remove('open');
		if (profileButton) profileButton.setAttribute('aria-expanded', 'false');
	}

	function toggleProfileDropdown() {
		if (!profileDropdown || !profileButton) return;
		var isOpen = profileDropdown.classList.contains('open');
		profileDropdown.classList.toggle('open', !isOpen);
		profileButton.setAttribute('aria-expanded', String(!isOpen));
	}

	if (profileButton && profileDropdown) {
		profileButton.addEventListener('click', function (event) {
			event.stopPropagation();
			toggleProfileDropdown();
		});

		profileDropdown.addEventListener('click', function (event) {
			event.stopPropagation();
		});

		document.addEventListener('click', closeProfileDropdown);
	}

	/* Mobile drawer */

	var mobileMenuButton = document.getElementById('ebMobileMenuButton');
	var mobileSidebarClose = document.getElementById('ebMobileSidebarClose');
	var sidebarOverlay = document.getElementById('ebSidebarOverlay');
	var sidebar = document.getElementById('ebSidebar');

	function openMobileMenu() {
		document.body.classList.add('menu-open');
		if (mobileMenuButton) mobileMenuButton.setAttribute('aria-expanded', 'true');
	}

	function closeMobileMenu() {
		document.body.classList.remove('menu-open');
		if (mobileMenuButton) mobileMenuButton.setAttribute('aria-expanded', 'false');
	}

	if (mobileMenuButton) {
		mobileMenuButton.addEventListener('click', function (event) {
			event.stopPropagation();

			if (document.body.classList.contains('menu-open')) {
				closeMobileMenu();
			} else {
				openMobileMenu();
			}
		});
	}

	if (mobileSidebarClose) mobileSidebarClose.addEventListener('click', closeMobileMenu);
	if (sidebarOverlay) sidebarOverlay.addEventListener('click', closeMobileMenu);

	if (sidebar) {
		sidebar.querySelectorAll('.eb-nav a').forEach(function (link) {
			link.addEventListener('click', function () {
				if (window.matchMedia('(max-width: 1120px)').matches) {
					closeMobileMenu();
				}
			});
		});
	}

	window.addEventListener('resize', function () {
		if (!window.matchMedia('(max-width: 1120px)').matches) {
			closeMobileMenu();
		}
	});

	document.addEventListener('keydown', function (event) {
		if (event.key === 'Escape') {
			closeProfileDropdown();
			closeMobileMenu();
		}
	});

	/* Document title from the page heading */

	var heading = document.querySelector('.eb-page-heading h1');
	if (heading) {
		var title = heading.textContent.trim();
		if (title) document.title = title + ' · Wiseman Education';
	}
})();
