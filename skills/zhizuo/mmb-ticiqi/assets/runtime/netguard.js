/*
 * MMB 提词器：只许待在工作台里，不许往任何地方发请求。
 *
 * 本地语音（Vosk）与镜头（MediaPipe Tasks）都是 WASM，库内部可能自带遥测或去网上取资源。
 * 这一层在它们之前装好，只放行同源（127.0.0.1 的工作台）、blob: 与 data:；别的地址一律拒绝。
 * 它拦的是「库自己偷偷联网」，不改变页面的功能：模型、wasm、脚本都由工作台从本机端出来。
 */
(function () {
  "use strict";

  var here = window.location.origin;

  function local(target) {
    try {
      var url = new URL(String(target), window.location.href);
      return url.origin === here || url.protocol === "blob:" || url.protocol === "data:" || url.protocol === "file:";
    } catch (error) {
      return false;
    }
  }

  function refuse(target) {
    return new Error("MMB 提词器不联网，已拦下一个指向页面之外的请求：" + String(target).slice(0, 160));
  }

  if (window.fetch) {
    var originalFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
      var target = typeof input === "string" ? input : (input && input.url) || "";
      if (!local(target)) return Promise.reject(refuse(target));
      return originalFetch(input, init);
    };
  }

  if (window.XMLHttpRequest) {
    var open = window.XMLHttpRequest.prototype.open;
    window.XMLHttpRequest.prototype.open = function (method, url) {
      if (!local(url)) throw refuse(url);
      return open.apply(this, arguments);
    };
  }

  if (window.WebSocket) {
    var NativeWebSocket = window.WebSocket;
    var GuardedWebSocket = function (url, protocols) {
      if (!local(url)) throw refuse(url);
      return protocols === undefined ? new NativeWebSocket(url) : new NativeWebSocket(url, protocols);
    };
    GuardedWebSocket.prototype = NativeWebSocket.prototype;
    window.WebSocket = GuardedWebSocket;
  }

  if (window.EventSource) {
    var NativeEventSource = window.EventSource;
    var GuardedEventSource = function (url, config) {
      if (!local(url)) throw refuse(url);
      return new NativeEventSource(url, config);
    };
    GuardedEventSource.prototype = NativeEventSource.prototype;
    window.EventSource = GuardedEventSource;
  }

  if (navigator.sendBeacon) {
    var sendBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = function (url, data) {
      return local(url) ? sendBeacon(url, data) : false;
    };
  }

  window.MMBNetGuard = { local: local };
})();
