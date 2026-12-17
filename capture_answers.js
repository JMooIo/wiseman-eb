/* ============================================================
   Wiseman LMS 答题流量抓取器
   用法 A（DevTools）：
     1. 登录 https://lms1.wiseman.com.hk ，进入课程页面
     2. F12 -> Console，粘贴本文件全部内容，回车
     3. 去点开课程/做题/切题（让页面发请求）
     4. 运行 ebDump() 看命中的"答案"响应；ebScanDom() 扫隐藏字段；ebSave() 存 JSON
   用法 B（Tampermonkey）：把整段包进
     // ==UserScript==
     // @match https://lms1.wiseman.com.hk/*
     // @run-at document-start
     // ==/UserScript==
   本段随页面每个导航重新注入，能抓到首屏请求。
   ============================================================ */
(function () {
  var KEY = /(answer|correct|solution|right_answer|\bans\b|\bkey\b|explanation|feedback)/i;
  var store = (window.__EB_CAPTURE__ = window.__EB_CAPTURE__ || { items: [], hits: [] });
  var MAXLEN = 3000000;

  function keep(kind, url, body) {
    if (typeof body !== 'string' || !body) return;
    if (body.length > MAXLEN) body = body.slice(0, MAXLEN);
    var item = { kind: kind, url: url, body: body, t: Date.now() };
    store.items.push(item);
    if (KEY.test(body)) {
      store.hits.push(item);
      console.log('%c[HIT] ' + url, 'color:#0c0', body.slice(0, 400));
    }
  }

  if (!window.__EB_FETCH_HOOKED__) {
    window.__EB_FETCH_HOOKED__ = true;
    var _fetch = window.fetch;
    window.fetch = function () {
      var args = arguments;
      return _fetch.apply(this, args).then(function (res) {
        try {
          var u = res.url || (args[0] && args[0].url) || String(args[0]);
          res.clone().text().then(function (t) { keep('fetch', u, t); });
        } catch (e) {}
        return res;
      });
    };
  }

  if (!window.__EB_XHR_HOOKED__) {
    window.__EB_XHR_HOOKED__ = true;
    var XHR = XMLHttpRequest.prototype;
    var _open = XHR.open, _send = XHR.send;
    XHR.open = function (m, u) { this.__eb_url = u; return _open.apply(this, arguments); };
    XHR.send = function () {
      var self = this;
      self.addEventListener('load', function () {
        try { keep('xhr', self.responseURL || self.__eb_url, self.responseText); } catch (e) {}
      });
      return _send.apply(this, arguments);
    };
  }

  window.ebScanDom = function () {
    var out = [];
    document.querySelectorAll('input[type=hidden], [data-answer], [data-correct], [data-correct-answer], [data-solution]').forEach(function (el) {
      out.push({
        tag: el.tagName, id: el.id, name: el.name, value: el.value,
        cls: (el.className || '').toString().slice(0, 80),
        answer: el.getAttribute('data-answer'),
        correct: el.getAttribute('data-correct'),
        solution: el.getAttribute('data-solution')
      });
    });
    console.table(out);
    return out;
  };

  window.ebDump = function () {
    console.log('%c捕获 ' + store.items.length + ' 条响应，命中 ' + store.hits.length + ' 条', 'color:#08f');
    store.hits.forEach(function (h, i) {
      console.log('--- [' + i + '] ' + h.kind + ' ' + h.url);
      console.log(h.body.slice(0, 1500));
    });
    return store.hits;
  };

  window.ebSave = function () {
    var blob = new Blob([JSON.stringify(store, null, 2)], { type: 'application/json' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'eb_capture_' + Date.now() + '.json';
    a.click();
    return a.download;
  };

  console.log('%c[EB] hook 已安装。做几道题后运行 ebDump() 查看命中；ebScanDom() 扫隐藏字段；ebSave() 存 JSON。', 'color:#08f');
})();
