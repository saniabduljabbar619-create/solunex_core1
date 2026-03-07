/*
Solunex JS / Web / Electron SDK
Compatible with secured Core-1 public API (/api/v1/license)
*/

(function (root, factory) {
  if (typeof module === 'object' && typeof module.exports === 'object') {
    module.exports = factory();
  } else if (typeof define === 'function' && define.amd) {
    define([], factory);
  } else {
    root.Solunex = factory();
  }
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const _isNode = (typeof process !== 'undefined' && process.versions && process.versions.node);
  const _isBrowser = (typeof window !== 'undefined' && typeof window.document !== 'undefined');

  function safeParse(str, fallback = null) {
    try { return JSON.parse(str); } catch (e) { return fallback; }
  }

  function uuidv4() {
    if (_isNode) {
      const cryptoNode = require('crypto');
      return cryptoNode.randomUUID();
    }
    const arr = crypto.getRandomValues(new Uint8Array(16));
    arr[6] = (arr[6] & 0x0f) | 0x40;
    arr[8] = (arr[8] & 0x3f) | 0x80;
    return [...arr].map((b, i) => {
      const s = b.toString(16).padStart(2, '0');
      return [4, 6, 8, 10].includes(i) ? '-' + s : s;
    }).join('');
  }

  function makeStore(opts = {}) {
    const prefix = opts.prefix || 'solunex_';

    if (_isNode) {
      const fs = require('fs');
      const path = require('path');
      const homedir = require('os').homedir();
      const base = path.join(homedir, opts.nodeDir || '.solunex');
      try { if (!fs.existsSync(base)) fs.mkdirSync(base, { recursive: true }); } catch (e) {}

      return {
        getItem: (k) => {
          try {
            const p = path.join(base, prefix + k + '.json');
            if (!fs.existsSync(p)) return null;
            return fs.readFileSync(p, 'utf8');
          } catch (e) { return null; }
        },
        setItem: (k, v) => {
          try {
            const p = path.join(base, prefix + k + '.json');
            fs.writeFileSync(p, typeof v === 'string' ? v : JSON.stringify(v), 'utf8');
          } catch (e) {}
        },
        removeItem: (k) => {
          try {
            const p = path.join(base, prefix + k + '.json');
            if (fs.existsSync(p)) fs.unlinkSync(p);
          } catch (e) {}
        }
      };
    }

    if (_isBrowser) {
      return {
        getItem: (k) => { try { return window.localStorage.getItem(prefix + k); } catch (e) { return null; } },
        setItem: (k, v) => { try { window.localStorage.setItem(prefix + k, typeof v === 'string' ? v : JSON.stringify(v)); } catch (e) {} },
        removeItem: (k) => { try { window.localStorage.removeItem(prefix + k); } catch (e) {} }
      };
    }

    const mem = {};
    return {
      getItem: (k) => (typeof mem[prefix + k] === 'undefined' ? null : mem[prefix + k]),
      setItem: (k, v) => { mem[prefix + k] = v; },
      removeItem: (k) => { delete mem[prefix + k]; }
    };
  }

  function sortKeysDeep(value) {
    if (Array.isArray(value)) return value.map(sortKeysDeep);
    if (value && typeof value === 'object') {
      const out = {};
      Object.keys(value).sort().forEach(k => { out[k] = sortKeysDeep(value[k]); });
      return out;
    }
    return value;
  }

  function canonicalJson(body) {
    if (!body) return '';
    if (typeof body === 'string') {
      const parsed = safeParse(body, null);
      if (parsed === null) return body.trim();
      return JSON.stringify(sortKeysDeep(parsed));
    }
    return JSON.stringify(sortKeysDeep(body));
  }

  function unixSeconds() {
    return Math.floor(Date.now() / 1000).toString();
  }

  function nonce() {
    return uuidv4().replace(/-/g, '');
  }

  function requestPath(url) {
    const u = new URL(url);
    const p = u.pathname.replace(/\/$/, '') || '/';
    return u.search ? `${p}${u.search}` : p;
  }

  async function signHexSha256(secret, text) {
    if (_isNode) {
      const cryptoNode = require('crypto');
      return cryptoNode.createHmac('sha256', secret).update(text).digest('hex');
    }

    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    const sig = await crypto.subtle.sign('HMAC', key, enc.encode(text));
    return Array.from(new Uint8Array(sig)).map(b => b.toString(16).padStart(2, '0')).join('');
  }

  async function httpRequest(url, opts = {}, sdk, pathOnly = null) {
    opts = Object.assign({ method: 'GET', headers: {} }, opts);

    const method = (opts.method || 'GET').toUpperCase();
    const body = canonicalJson(opts.body || '');

    if (sdk.apiKey) {
      opts.headers[sdk.apiKeyHeader || 'X-API-KEY'] = sdk.apiKey;
    }

    if (sdk.hmacSecret) {
      const ts = unixSeconds();
      const n = nonce();
      const path = pathOnly || requestPath(url);
      const base = `${ts}:${n}:${method}:${path}:${body}`;
      const sig = await signHexSha256(sdk.hmacSecret, base);

      opts.headers['X-Solunex-Timestamp'] = ts;
      opts.headers['X-Solunex-Nonce'] = n;
      opts.headers['X-Solunex-Signature'] = sig;
    }

    if (_isNode) {
      let fetchFn = global.fetch;
      if (!fetchFn) {
        try { fetchFn = require('node-fetch'); } catch (e) {}
      }
      if (!fetchFn) throw new Error('fetch not available in Node.');
      const res = await fetchFn(url, opts);
      const txt = await res.text();
      try { return JSON.parse(txt); } catch (e) { return txt; }
    }

    const res = await fetch(url, opts);
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return await res.json();
    return await res.text();
  }

  function createSDK() {
    const sdk = {
      apiBase: null,
      apiKey: null,
      apiKeyHeader: 'X-API-KEY',
      hmacSecret: null,
      environment: null,
      store: makeStore(),

      init: function (opts = {}) {
        if (!opts || !opts.apiBase) throw new Error('apiBase required (ex: https://host/api/v1/license)');
        this.apiBase = opts.apiBase.replace(/\/$/, '');
        this.apiKey = opts.apiKey || null;
        this.apiKeyHeader = opts.apiKeyHeader || 'X-API-KEY';
        this.hmacSecret = opts.hmacSecret || null;
        this.environment = opts.environment || 'production';
        this.store = makeStore({ prefix: opts.prefix || 'solunex_' });
        if (!this.store.getItem('device_id')) this.store.setItem('device_id', uuidv4());
        return this;
      },

      getDeviceId: function () { return this.store.getItem('device_id'); },

      check: async function (licenseKey) {
        if (!licenseKey) throw new Error('licenseKey required');
        const path = `/check/${encodeURIComponent(licenseKey)}`;
        const url = this.apiBase + path;
        return await httpRequest(url, { method: 'GET' }, this, path);
      },

      validate: async function (licenseKey, meta = {}) {
        if (!licenseKey) throw new Error('licenseKey required');
        const path = '/validate';
        const payload = { license_key: licenseKey, device_id: this.getDeviceId(), meta };
        return await httpRequest(this.apiBase + path, {
          method: 'POST',
          body: JSON.stringify(payload),
          headers: { 'Content-Type': 'application/json' }
        }, this, path);
      },

      activate: async function (licenseKey, meta = {}) {
        if (!licenseKey) throw new Error('licenseKey required');
        const path = '/activate';
        const payload = { license_key: licenseKey, device_id: this.getDeviceId(), meta };
        return await httpRequest(this.apiBase + path, {
          method: 'POST',
          body: JSON.stringify(payload),
          headers: { 'Content-Type': 'application/json' }
        }, this, path);
      },

      info: async function (licenseKey) {
        if (!licenseKey) throw new Error('licenseKey required');
        const path = `/info/${encodeURIComponent(licenseKey)}`;
        return await httpRequest(this.apiBase + path, { method: 'GET' }, this, path);
      }
    };

    return sdk;
  }

  return {
    create: createSDK,
    env: { isNode: _isNode, isBrowser: _isBrowser }
  };
}));
