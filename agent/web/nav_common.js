/* 工作台公共导航组件（单一来源，新增入口只需改 NAV_ITEMS）
 *
 * 用法：
 *   <link rel="stylesheet" href="/nav_common.css">
 *   <nav class="primary" data-nav></nav>
 *   <script src="/nav_common.js"></script>
 *
 * 页面无需关心链接与高亮，组件按 location.pathname 自动判定当前页。
 */
(function (global) {
  "use strict";

  var NAV_ITEMS = [
    { href: "/capture", label: "数据采集" },
    { href: "/storage", label: "数据存储" },
    { href: "/planning", label: "路径规划" },
    { href: "/semantic", label: "语义感知" },
    { href: "/agent", label: "Agent巡检" }
    // 后续新增（例如 { href:"/agent", label:"Agent 巡检" }）只需在此追加一行
  ];

  function currentPath() {
    var p = global.location.pathname.replace(/\/+$/, "");
    return p === "" ? "/" : p;
  }

  function isActive(href) {
    var cur = currentPath();
    if (cur === href) return true;
    // /capture 兼容旧别名
    if (href === "/capture" && (cur === "/capture12" || cur === "/capture04")) return true;
    return false;
  }

  function render(target) {
    var items = NAV_ITEMS;
    var html = items.map(function (it) {
      var cls = it.disabled ? "disabled" : (isActive(it.href) ? "active" : "");
      var attrs = 'href="' + it.href + '"' + (cls ? ' class="' + cls + '"' : "");
      if (it.disabled) attrs += ' aria-disabled="true" tabindex="-1"';
      return "<a " + attrs + ">" + it.label + "</a>";
    }).join("");
    target.innerHTML = html;
  }

  function mount() {
    var targets = document.querySelectorAll("[data-nav]");
    for (var i = 0; i < targets.length; i++) render(targets[i]);
  }

  global.P3Nav = {
    items: NAV_ITEMS,
    render: mount,
    addItem: function (item) { NAV_ITEMS.push(item); mount(); }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})(window);
