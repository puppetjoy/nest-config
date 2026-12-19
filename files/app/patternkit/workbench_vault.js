// Workbench Firefox AutoConfig, appended to the image's firefox.cfg.
(() => {
  const { classes: Cc, interfaces: Ci } = Components;
  const id = "{446900e4-71c2-419f-a6a7-df9c091e268b}";
  const proxy = Cc["@mozilla.org/network/protocol-proxy-service;1"]
    .getService(Ci.nsIProtocolProxyService);
  const secret = Components.utils.getGlobalForObject(ChromeUtils.importESModule("resource://gre/modules/AppConstants.sys.mjs").AppConstants).IOUtils.readUTF8("/run/vault-route/key");

  async function choose(channel, fallback) {
    const uri = channel.URI;
    if (!(uri.schemeIs("https") || uri.schemeIs("wss")) ||
        uri.asciiHost !== "vault.thesatelliteoflove.net" ||
        ![-1, 443].includes(uri.port) || uri.userPass) return fallback;
    const info = channel.loadInfo;
    const principal = info.loadingPrincipal;
    if (!principal?.schemeIs("moz-extension") || principal.addonId !== id ||
        !principal.equals(info.triggeringPrincipal) || info.redirectChain.length ||
        ![Ci.nsIContentPolicy.TYPE_FETCH, Ci.nsIContentPolicy.TYPE_XMLHTTPREQUEST, Ci.nsIContentPolicy.TYPE_WEBSOCKET]
          .includes(info.externalContentPolicyType)) return fallback;

    const { AddonManager } = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
    const addon = await AddonManager.getAddonByID(id);
    const key = await secret;
    if (!addon?.isActive || addon.temporarilyInstalled ||
        addon.signedState !== AddonManager.SIGNEDSTATE_SIGNED ||
        !principal.addonPolicy?.active || !/^[a-f0-9]{64}$/.test(key)) return fallback;
    return proxy.newProxyInfo("https", "patternkit-vault-route.ai.svc", 3129,
      "Bearer " + key, "workbench-bitwarden", 0, 0, null);
  }

  proxy.registerChannelFilter({
    applyFilter(channel, fallback, callback) {
      choose(channel, fallback).then(result => callback.onProxyFilterResult(result),
        () => callback.onProxyFilterResult(fallback));
    },
  }, 0);
})();
