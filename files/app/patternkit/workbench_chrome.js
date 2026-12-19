// Firefox normally clips the content viewport below 500px even when X
// shrinks the outer window. Only relax the main browser chrome minimum.
(() => {
  const { classes: Cc, interfaces: Ci } = Components;
  const sheets = Cc['@mozilla.org/content/style-sheet-service;1'].getService(Ci.nsIStyleSheetService);
  const io = Cc['@mozilla.org/network/io-service;1'].getService(Ci.nsIIOService);
  const css = '@-moz-document url("chrome://browser/content/browser.xhtml") { #main-window:not([popup-window]) { min-width: 0 !important; } }';
  sheets.loadAndRegisterSheet(io.newURI('data:text/css;charset=utf-8,' + encodeURIComponent(css)), sheets.USER_SHEET);
})();
