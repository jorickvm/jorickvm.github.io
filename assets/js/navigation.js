(function () {
  // The menu button's open and close labels depend on runtime state, so this
  // script sets them. build_site.py emits window.AtlasDaysNavStrings per
  // locale; the English strings are the fallback.
  var strings = window.AtlasDaysNavStrings || {};
  var labelOpen = strings.menuOpen || 'Open navigation menu';
  var labelClose = strings.menuClose || 'Close navigation menu';

  // Fit the navigation to its container and translated labels, keeping the
  // wordmark while first compacting the language and download controls.
  var header = document.querySelector('.top-bar');
  if (header) {
    var headerInner = header.querySelector('.top-bar-inner');
    var brand = header.querySelector('.brand');
    var links = header.querySelector('.top-links');
    var fitHeader = function () {
      var previous = header.dataset.navLayout;
      var layouts = ['full', 'compact', 'icons'];
      var layout = 'drawer';
      for (var i = 0; i < layouts.length; i++) {
        header.dataset.navLayout = layouts[i];
        var needed = brand.getBoundingClientRect().width + links.getBoundingClientRect().width +
          parseFloat(getComputedStyle(headerInner).columnGap);
        if (needed <= headerInner.clientWidth) {
          layout = layouts[i];
          break;
        }
      }
      header.dataset.navLayout = layout;
      if (layout !== previous) {
        header.querySelectorAll('.mobile-menu[open], .nav-group[open]').forEach(function (menu) {
          var focused = menu.contains(document.activeElement);
          menu.open = false;
          if (focused) {
            var target = layout === 'drawer' ? header.querySelector('.mobile-menu > summary') : brand;
            target.focus({preventScroll: true});
          }
        });
      }
    };
    fitHeader();
    if (window.ResizeObserver) {
      var headerObserver = new ResizeObserver(fitHeader);
      headerObserver.observe(headerInner);
      headerObserver.observe(links);
    }
    window.addEventListener('resize', fitHeader);
    if (document.fonts) document.fonts.ready.then(fitHeader);
  }

  var menus = document.querySelectorAll('.mobile-menu');
  // Header disclosures that close on Escape or on an outside click. Only the
  // mobile menu relabels its summary; the dropdowns already show a visible,
  // translated label. .mobile-nav-group sits inside .mobile-menu, so a click
  // elsewhere in the open drawer collapses the group but not the drawer.
  var disclosures = document.querySelectorAll('.mobile-menu, .mobile-nav-group, .nav-group, .lang-switch');

  // `:scope > summary` targets the menu's own summary, not the one of the
  // nested use-cases disclosure inside the drawer.
  menus.forEach(function (menu) {
    menu.addEventListener('toggle', function () {
      var summary = menu.querySelector(':scope > summary');
      if (summary) {
        summary.setAttribute('aria-label', menu.open ? labelClose : labelOpen);
      }
    });
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    disclosures.forEach(function (menu) {
      if (!menu.open) return;
      menu.open = false;
      var summary = menu.querySelector(':scope > summary');
      if (summary) summary.focus();
    });
  });

  document.addEventListener('click', function (event) {
    disclosures.forEach(function (menu) {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
  });

  // QR popovers remain open across the button, hover bridge and QR link.
  var qrButtons = document.querySelectorAll('.nav-cta-wrap, .hx-final-button');
  qrButtons.forEach(function (wrap) {
    wrap.addEventListener('mouseleave', function () {
      if (!wrap.contains(document.activeElement)) wrap.classList.remove('is-qr-dismissed');
    });
    wrap.addEventListener('focusout', function (event) {
      if (!wrap.matches(':hover') && !wrap.contains(event.relatedTarget)) wrap.classList.remove('is-qr-dismissed');
    });
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    qrButtons.forEach(function (wrap) {
      var focused = wrap.contains(document.activeElement);
      if (!wrap.matches(':hover') && !focused) return;
      wrap.classList.add('is-qr-dismissed');
      if (focused) {
        var button = wrap.querySelector('.top-cta, .hx-btn');
        if (button) button.focus({preventScroll: true});
      }
    });
  });

  // A Learn guide's tracker button opens the app through go.atlasdays.app,
  // which only an iPhone or iPad can follow. Anywhere else a click goes to the
  // App Store, and the hover QR code below holds the tracker link, so a phone
  // that scans it opens the tracker (or the import page, without the app).
  var appleTouch = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  if (!appleTouch) {
    document.querySelectorAll('a[data-tracker-preset][data-desktop-href]').forEach(function (link) {
      link.setAttribute('data-tracker-href', link.getAttribute('href'));
      link.href = link.getAttribute('data-desktop-href');
    });
  }

  // Tracker QR codes are drawn in the browser on first hover, in the style of
  // the calculators' codes, with the generator the calculators already load.
  var scriptSrc = (document.currentScript && document.currentScript.src) || '';
  var loadQr = function (done) {
    if (window.qrcode) return done();
    var s = document.createElement('script');
    s.src = scriptSrc.replace(/navigation\.js(\?[^#]*)?$/, 'vendor/qrcode-generator.js$1');
    s.onload = done;
    document.head.appendChild(s);
  };
  var qrSvg = function (text) {
    var dark = '#0a1420', light = '#ebebeb', m = 2, round = 0.9;
    var q = window.qrcode(0, 'Q');
    q.addData(text);
    q.make();
    var n = q.getModuleCount(), total = n + 2 * m;
    var img = total * (n <= 45 ? 0.3 : 0.24), box = img * 1.12, at = (total - box) / 2, imgAt = (total - img) / 2;
    var finder = function (r, c) { return (r < 7 && c < 7) || (r < 7 && c >= n - 7) || (r >= n - 7 && c < 7); };
    var cleared = function (r, c) { var x = c + m + 0.5, y = r + m + 0.5; return x >= at && x <= at + box && y >= at && y <= at + box; };
    var on = function (r, c) { return r >= 0 && c >= 0 && r < n && c < n && q.isDark(r, c) && !finder(r, c) && !cleared(r, c); };
    var cell = function (x, y, tl, tr, br, bl) {
      return 'M' + (x + tl) + ' ' + y + 'H' + (x + 1 - tr) + (tr ? 'Q' + (x + 1) + ' ' + y + ' ' + (x + 1) + ' ' + (y + tr) : '') +
        'V' + (y + 1 - br) + (br ? 'Q' + (x + 1) + ' ' + (y + 1) + ' ' + (x + 1 - br) + ' ' + (y + 1) : '') +
        'H' + (x + bl) + (bl ? 'Q' + x + ' ' + (y + 1) + ' ' + x + ' ' + (y + 1 - bl) : '') +
        'V' + (y + tl) + (tl ? 'Q' + x + ' ' + y + ' ' + (x + tl) + ' ' + y : '') + 'Z';
    };
    var rad = 0.5 * round, d = '';
    for (var r = 0; r < n; r++) for (var c = 0; c < n; c++) {
      if (!on(r, c)) continue;
      var up = on(r - 1, c), right = on(r, c + 1), down = on(r + 1, c), left = on(r, c - 1);
      d += cell(c + m, r + m, !up && !left ? rad : 0, !up && !right ? rad : 0, !down && !right ? rad : 0, !down && !left ? rad : 0);
    }
    var rect = function (x, y, w, k, fill) { return '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + w + '" rx="' + w * k + '" fill="' + fill + '"/>'; };
    var eyes = '';
    [[m, m], [m + n - 7, m], [m, m + n - 7]].forEach(function (o) {
      eyes += rect(o[0], o[1], 7, 0.23, dark) + rect(o[0] + 1, o[1] + 1, 5, 0.24, light) + rect(o[0] + 2, o[1] + 2, 3, 0.28, dark);
    });
    var icon = scriptSrc.replace(/js\/navigation\.js(\?[^#]*)?$/, 'brand/app-icon-qr.webp');
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + total + ' ' + total + '" role="img" aria-hidden="true">' +
      '<rect width="' + total + '" height="' + total + '" fill="' + light + '"/>' +
      '<path d="' + d + '" fill="' + dark + '"/>' + eyes + rect(at, at, box, 0.18, light) +
      '<defs><clipPath id="nav-qr-icon"><rect x="' + imgAt + '" y="' + imgAt + '" width="' + img + '" height="' + img + '" rx="' + img * 0.22 + '"/></clipPath></defs>' +
      '<image href="' + icon + '" x="' + imgAt + '" y="' + imgAt + '" width="' + img + '" height="' + img + '" clip-path="url(#nav-qr-icon)"/></svg>';
  };

  // Every other AtlasDays download link shows the header's QR code on hover or
  // keyboard focus, on wide screens with a pointer. The popover is a copy of
  // the header's, so it carries the same image, link and translated caption;
  // a tracker button swaps in its own code and caption.
  var headerQr = document.querySelector('.nav-qr-popup');
  var wide = window.matchMedia && matchMedia('(min-width: 861px) and (hover: hover)');
  if (headerQr && wide) {
    var popover = null;
    var owner = null;
    var hideTimer = null;
    var place = function (link) {
      // A full-width link (the article app line) anchors under its call to action.
      var rect = (link.querySelector('.app-line-cta') || link).getBoundingClientRect();
      var width = popover.offsetWidth;
      var height = popover.offsetHeight;
      var left = Math.min(Math.max(rect.left + rect.width / 2 - width / 2, 12), document.documentElement.clientWidth - width - 12);
      var below = rect.bottom + 10 + height <= innerHeight;
      var top = below ? rect.bottom + 10 : rect.top - 10 - height;
      popover.classList.toggle('is-above', !below);
      popover.style.left = (left + scrollX) + 'px';
      popover.style.top = (top + scrollY) + 'px';
    };
    var show = function (link) {
      if (!wide.matches) return;
      clearTimeout(hideTimer);
      if (!popover) {
        popover = headerQr.cloneNode(true);
        popover.className = 'qr-popover';
        popover.tabIndex = -1;
        popover.querySelector('img').removeAttribute('loading');
        popover.addEventListener('mouseenter', function () { clearTimeout(hideTimer); });
        popover.addEventListener('mouseleave', function () { hide(); });
        document.body.appendChild(popover);
        popover.code = document.createElement('div');
        popover.code.className = 'qr-code';
        popover.querySelector('img').after(popover.code);
        popover.caption = popover.querySelector(':scope > span');
        popover.defaultCaption = popover.caption.textContent;
      }
      owner = link;
      var tracker = link.getAttribute('data-tracker-href');
      popover.querySelector('img').hidden = !!tracker;
      popover.code.hidden = !tracker;
      popover.caption.textContent = (tracker && link.getAttribute('data-qr-caption')) || popover.defaultCaption;
      if (tracker && popover.code.getAttribute('data-for') !== tracker) {
        popover.code.setAttribute('data-for', tracker);
        popover.code.innerHTML = '';
        loadQr(function () {
          if (popover.code.getAttribute('data-for') !== tracker) return;
          popover.code.innerHTML = qrSvg(tracker);
          if (owner) place(owner);
        });
      }
      popover.classList.add('is-open');
      place(link);
    };
    var hide = function (now) {
      clearTimeout(hideTimer);
      hideTimer = setTimeout(function () {
        if (popover) popover.classList.remove('is-open');
        owner = null;
      }, now ? 0 : 120);
    };
    document.querySelectorAll('a[href^="https://apps.apple.com/"][href*="/id6760133544"]').forEach(function (link) {
      if (link.closest('.nav-cta-wrap, .hx-final-button, .hx-recap, .daycal, .qr-popover')) return;
      link.addEventListener('mouseenter', function () { show(link); });
      link.addEventListener('mouseleave', function () { hide(); });
      link.addEventListener('focus', function () { show(link); });
      link.addEventListener('blur', function () { hide(); });
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && owner) hide(true);
    });
    addEventListener('scroll', function () { if (owner) place(owner); }, {passive: true});
  }

  // Tracker-only links use the app scheme inside its own browser.
  var trackerLinks = document.querySelectorAll('a[data-tracker-preset]');
  if (trackerLinks.length) {
    // The page head marks a reader inside the app's own browser.
    var fromApp = document.documentElement.getAttribute('data-from') === 'app';
    if (fromApp) trackerLinks.forEach(function (link) {
      link.href = 'atlasdays://import#v=2&c=learn&p=' + encodeURIComponent(link.dataset.trackerPreset);
    });
  }

  // Contact links carry the address split across data-email-user and
  // data-email-domain, so the markup holds no scrapeable email. Every page
  // loads this script, so the address is assembled here.
  document.querySelectorAll('[data-email-user][data-email-domain]').forEach(function (link) {
    var address = link.getAttribute('data-email-user') + '@' + link.getAttribute('data-email-domain');
    link.textContent = address;
    link.href = 'mai' + 'lto:' + address;
  });

  // A browser opted out with ?notrack sends no analytics; its footer says so
  // next to the copyright. ?notrack=off opts back in. Other browsers see no
  // change. The query parameter is read here too, so the note is right on the
  // page that sets or clears the flag, whatever order the scripts run in.
  try {
    var notrack = new URLSearchParams(location.search).get('notrack');
    var optedOut = notrack === null ? !!localStorage.getItem('atlasdays-notrack') : notrack !== 'off';
    var credit = document.querySelector('.site-footer-credit');
    if (optedOut && credit) {
      var group = document.createElement('span');
      group.className = 'site-footer-credit-group';
      group.style.whiteSpace = 'nowrap';
      credit.parentNode.insertBefore(group, credit);
      group.appendChild(credit);
      var note = document.createElement('span');
      note.lang = 'en';
      note.textContent = ' · notrack';
      note.style.opacity = '0.7';
      group.appendChild(note);
    }
  } catch (e) {}
})();
