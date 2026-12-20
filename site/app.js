// Shows posts from the CloudKit public database, by zip code.
// Field names match Shared/Models.swift and Config/CloudKitSchema.ckdb in the app repo (4x13/Local-Businesses).
(function () {
  'use strict';

  const config = window.LOCAL_BUSINESSES_CONFIG;
  const STORAGE_KEY = 'localBusinesses.zipCodes';
  const KINDS = { special: 'Special', dailyDeal: 'Daily Deal', event: 'Event', news: 'News' };
  const CATEGORIES = {
    restaurant: 'Restaurant', cafe: 'Café', bar: 'Bar & Brewery', bakery: 'Bakery', grocery: 'Grocery & Market',
    retail: 'Shop', salon: 'Salon & Spa', fitness: 'Fitness', services: 'Services', entertainment: 'Entertainment', other: 'Other',
  };

  const els = {
    form: document.getElementById('zip-form'),
    input: document.getElementById('zip-input'),
    zips: document.getElementById('zip-list'),
    kinds: document.getElementById('kind-filter'),
    status: document.getElementById('status'),
    feed: document.getElementById('feed'),
  };

  let database = null;
  let memberships = null;
  let posts = [];
  let businesses = new Map();
  let kindFilter = null;
  let zipCodes = initialZipCodes();

  function initialZipCodes() {
    const fromURL = new URLSearchParams(location.search).get('zip');
    if (fromURL) return normalizeList(fromURL.split(','));
    try { return normalizeList(JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')); } catch { return []; }
  }

  function normalizeList(list) {
    return [...new Set(list.map((z) => String(z).replace(/\D/g, '').slice(0, 5)).filter((z) => z.length === 5))]
      .slice(0, config.maxZipCodes);
  }

  function saveZipCodes() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(zipCodes));
    const url = new URL(location.href);
    if (zipCodes.length) url.searchParams.set('zip', zipCodes.join(',')); else url.searchParams.delete('zip');
    history.replaceState(null, '', url);
  }

  // ---- Rendering --------------------------------------------------------

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === 'class') node.className = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    for (const child of children.flat()) {
      if (child == null || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  function renderZipCodes() {
    els.zips.replaceChildren(...zipCodes.map((zip) =>
      el('li', {}, zip, el('button', {
        type: 'button', 'aria-label': `Stop following ${zip}`,
        onclick: () => { zipCodes = zipCodes.filter((z) => z !== zip); saveZipCodes(); renderZipCodes(); load(); },
      }, '×'))));
  }

  function renderKinds() {
    const chip = (label, value) => el('button', {
      type: 'button', class: kindFilter === value ? 'chip on' : 'chip', 'aria-pressed': String(kindFilter === value),
      onclick: () => { kindFilter = value; renderKinds(); renderFeed(); },
    }, label);
    els.kinds.replaceChildren(chip('All', null), ...Object.entries(KINDS).map(([k, label]) => chip(label, k)));
  }

  function renderFeed() {
    const visible = posts.filter((p) => !kindFilter || p.kind === kindFilter);
    if (!zipCodes.length) {
      setStatus('Add a zip code to see specials and deals near you.');
    } else if (!visible.length) {
      setStatus(`No posts yet in ${zipCodes.join(', ')}.`);
    } else {
      setStatus('');
    }
    els.feed.replaceChildren(...visible.map(renderPost));
  }

  function renderPost(post) {
    const business = businesses.get(post.businessID) || {};
    const date = new Date(post.postedAt);
    const contact = [
      business.phone && el('a', { href: 'tel:' + business.phone.replace(/[^\d+]/g, '') }, 'Call'),
      business.address && el('a', {
        href: 'https://maps.apple.com/?q=' + encodeURIComponent([post.businessName, business.address, post.zipCode].join(', ')),
        target: '_blank', rel: 'noopener',
      }, 'Directions'),
      business.website && el('a', { href: safeURL(business.website), target: '_blank', rel: 'noopener nofollow' }, 'Website'),
    ].filter(Boolean);

    return el('article', { class: 'post' },
      el('header', {},
        business.logo ? el('img', { class: 'logo', src: business.logo, alt: '' }) : el('span', { class: 'logo placeholder', 'aria-hidden': 'true' }, post.businessName.slice(0, 1)),
        el('div', {},
          el('h2', {}, post.businessName),
          el('p', { class: 'meta' }, `${CATEGORIES[post.category] || 'Local business'} · ${post.zipCode}`)),
        el('span', { class: 'badge' }, KINDS[post.kind] || 'News')),
      el('h3', {}, post.title),
      post.body && el('p', { class: 'body' }, post.body),
      post.photos.length ? el('div', { class: 'photos' }, post.photos.map((src) => el('img', { src, alt: '', loading: 'lazy' }))) : null,
      el('footer', {},
        el('time', { datetime: date.toISOString() }, date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })),
        post.expiresAt ? ` · Ends ${new Date(post.expiresAt).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}` : '',
        contact.length ? el('span', { class: 'contact' }, contact) : null));
  }

  function safeURL(text) {
    const url = text.includes('://') ? text : 'https://' + text;
    return /^https?:\/\//i.test(url) ? url : '#';
  }

  function setStatus(text) { els.status.textContent = text; }

  // ---- CloudKit ---------------------------------------------------------

  function field(record, name) {
    const f = record.fields[name];
    return f ? f.value : undefined;
  }

  async function load() {
    renderZipCodes();
    if (!database || !zipCodes.length) { posts = []; renderFeed(); return; }
    setStatus('Loading…');
    try {
      const response = await database.performQuery({
        recordType: 'Post',
        filterBy: [{ fieldName: 'zipCode', comparator: 'IN', fieldValue: { value: zipCodes, type: 'STRING_LIST' } }],
        sortBy: [{ fieldName: 'postedAt', ascending: false }],
      }, { resultsLimit: config.feedLimit });
      if (response.hasErrors) throw response.errors[0];

      const now = Date.now();
      const fetched = response.records.map((r) => ({
        id: r.recordName,
        businessID: field(r, 'business') && field(r, 'business').recordName,
        businessName: field(r, 'businessName') || '',
        category: field(r, 'category'),
        zipCode: field(r, 'zipCode') || '',
        kind: field(r, 'kind'),
        title: field(r, 'title') || '',
        body: field(r, 'body') || '',
        photos: (field(r, 'photos') || []).map((a) => a.downloadURL),
        postedAt: field(r, 'postedAt') || r.created.timestamp,
        expiresAt: field(r, 'expiresAt'),
        creator: r.created && r.created.userRecordName,
      })).filter((p) => p.businessID && (!p.expiresAt || p.expiresAt > now));

      const [list] = await Promise.all([
        loadMemberships(),
        loadBusinesses([...new Set(fetched.map((p) => p.businessID))]),
      ]);
      // Only posts from a business Apple has confirmed is paid up (the GitHub membership check),
      // written by that business's owner.
      posts = fetched.filter((p) => {
        const b = businesses.get(p.businessID);
        const paid = list[p.businessID];
        return b && paid && Date.parse(paid.activeUntil) > now && b.creator === p.creator && b.id === 'business' + b.creator;
      });
      renderFeed();
    } catch (error) {
      console.error(error);
      setStatus("Couldn't load posts right now. Please try again in a moment.");
    }
  }

  async function loadBusinesses(ids) {
    const missing = ids.filter((id) => !businesses.has(id));
    if (!missing.length) return;
    const response = await database.fetchRecords(missing.map((recordName) => ({ recordName })));
    for (const r of response.records || []) {
      if (!r.fields) continue;
      businesses.set(r.recordName, {
        id: r.recordName,
        address: field(r, 'address') || '',
        phone: field(r, 'phone') || '',
        website: field(r, 'website') || '',
        logo: field(r, 'logo') && field(r, 'logo').downloadURL,
        creator: r.created && r.created.userRecordName,
      });
    }
  }

  // Published by .github/workflows/memberships.yml in this repo. Nothing a business app writes can change it.
  async function loadMemberships() {
    if (memberships && Date.now() - memberships.fetchedAt < 5 * 60 * 1000) return memberships.businesses;
    const response = await fetch('data/memberships.json?t=' + Math.floor(Date.now() / 60000), { cache: 'no-store' });
    if (!response.ok) throw new Error('memberships ' + response.status);
    const data = await response.json();
    memberships = { fetchedAt: Date.now(), businesses: data.businesses || {} };
    return memberships.businesses;
  }

  // ---- Start ------------------------------------------------------------

  els.form.addEventListener('submit', (event) => {
    event.preventDefault();
    const [zip] = normalizeList([els.input.value]);
    if (!zip) { els.input.setCustomValidity('Enter a five-digit zip code.'); els.input.reportValidity(); return; }
    els.input.setCustomValidity('');
    if (!zipCodes.includes(zip) && zipCodes.length < config.maxZipCodes) zipCodes.push(zip);
    els.input.value = '';
    saveZipCodes();
    load();
  });
  els.input.addEventListener('input', () => els.input.setCustomValidity(''));

  window.startLocalBusinesses = function () {
    CloudKit.configure({
      containers: [{
        containerIdentifier: config.containerIdentifier,
        apiTokenAuth: { apiToken: config.apiToken, persist: false },
        environment: config.environment,
      }],
    });
    database = CloudKit.getDefaultContainer().publicCloudDatabase;
    load();
  };

  renderKinds();
  renderZipCodes();
  renderFeed();
})();
