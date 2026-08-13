var getRootUrl = function () {
  var origin = window.location.origin;
  if (origin.indexOf("local") > -1) {
    origin = origin.replace("local.", "qa.").replace(":3001", "");
  }
  return origin;
};
var getAssetsUrl = function () {
  let assetsUrl = window.location.origin;
  if (assetsUrl.indexOf("local") > -1 || assetsUrl.indexOf("qa.") > -1) {
    assetsUrl = assetsUrl.replace("local.", "qa.").replace(":3001", "");
    assetsUrl = assetsUrl.replace("qa.", "qa-assets.");
  } else if (assetsUrl.indexOf("reg.") > -1) {
    assetsUrl = assetsUrl.replace("reg.", "reg-assets.");
  } else if (assetsUrl.indexOf("stg.") > -1) {
    assetsUrl = assetsUrl.replace("stg.", "stg-assets.");
  } else {
    if (assetsUrl.indexOf("www.") > -1) {
      assetsUrl = assetsUrl.replace("www.", "assets.");
    } else {
      assetsUrl = "https://assets." + assetsUrl.split("https://")[1];
    }
  }
  return assetsUrl.replace("www.", "assets.");
};
var callAjax = function (
  url,
  method,
  async,
  withCredentials,
  callback,
  resolve,
  data,
  reject
) {
  var xmlhttp;
  xmlhttp = new XMLHttpRequest();
  xmlhttp.onerror = function () {
    if (reject) {
      reject(null, xmlhttp.responseText);
    }
  };
  xmlhttp.onload = function () {
    if (xmlhttp.readyState == 4 && xmlhttp.status == 200) {
      if (callback)
        if (resolve) {
          callback(xmlhttp.responseText, resolve);
        } else {
          callback(xmlhttp.responseText);
        }
    } else {
      if (callback) {
        if (resolve) {
          callback(null, resolve);
        } else {
          callback(null);
        }
      }
    }
  };
  xmlhttp.open(method, url, async);
  if (withCredentials) xmlhttp.withCredentials = true;

  if (data) {
    xmlhttp.setRequestHeader("Content-Type", "application/json;charset=UTF-8");
    xmlhttp.send(data);
  } else {
    xmlhttp.send();
  }
};
var readCookie = function (name) {
  var nameEQ = name + "=";
  var ca = document.cookie.split(";");
  for (var i = 0; i < ca.length; i++) {
    var c = ca[i];
    while (c.charAt(0) == " ") c = c.substring(1, c.length);
    if (c.indexOf(nameEQ) == 0) return c.substring(nameEQ.length, c.length);
  }
  return null;
};
var createCookie = function (name, value, days, domain) {
  var expires = "";
  var _domain = "";
  var secure = ";secure";
  if (days) {
    var date = new Date();
    date.setTime(date.getTime() + days * 24 * 60 * 60 * 1000);
    expires = "; expires=" + date.toGMTString();
  } else expires = "";

  if (domain) {
    _domain = "; domain=" + domain;
  }
  document.cookie =
    name + "=" + value + secure + expires + _domain + "; path=/;";
};

var loadGTM = function () {
  (function (w, d, s, l, i) {
    w[l] = w[l] || [];
    w[l].push({ "gtm.start": new Date().getTime(), event: "gtm.js" });
    var f = d.getElementsByTagName(s)[0],
      j = d.createElement(s),
      dl = l != "dataLayer" ? "&l=" + l : "";
    j.async = true;
    j.src = "https://www.googletagmanager.com/gtm.js?id=" + i + dl;
    f.parentNode.insertBefore(j, f);
  })(window, document, "script", "dataLayer", "GTM-TJ4TXJL9");
};

var loadJs = function (src, async, callback, crossorigin, defer) {
  var s, r, t;
  r = false;
  s = document.createElement("script");
  s.type = "text/javascript";
  s.src = src;
  if (crossorigin) {
    s.crossOrigin = "anonymous";
  }
  s.async = async != null && async != undefined ? async : true;
  s.defer = defer != null && defer != undefined ? defer : false;
  s.onload = s.onreadystatechange = function () {
    if (
      !r &&
      (!this.readyState ||
        this.readyState == "complete" ||
        this.readyState == "loaded")
    ) {
      r = true;
      callback && callback();
    }
  };
  t = document.getElementsByTagName("script")[0];
  if (t && t.parentNode) {
    t?.parentNode?.insertBefore(s, t);
  } else {
    (document.head || document.body)?.appendChild(s);
  }
};
var loadJsWithKey = function (src, id, key) {
  var f = document.createElement("script");
  f.setAttribute("src", src);
  f.setAttribute("id", id);
  f.setAttribute("data-app-key", key);
  if (typeof f != "undefined")
    document.getElementsByTagName("head")[0].appendChild(f);
};
var _CONSTANTS = {
  USER_STATUS: "UserStatus",
  VSUID: "vsuid",
  COMMON: "common",
  CCPA_STATUS: "CCPA_STATUS",
  SHOW_COOKIE_CONSENT_BANNER: "show_cookie_consent_banner",
  TEST_COUNTRY: "testcountry",
  LAYER_ID: "e_layer",
  VSTR: "vstr",
  SESSION_ID: "_session_id",
  CLEAR_COOKIE: "clearCookie",
  SOFT_REG_POPUP_DISPLAYED: "softRegPopupDisplayed",
  JOBS_COUNT: "jobs_type_count",
  WIZARD_DATA: "wizard_data",
  WIZARD_FLOW: "wizard_flow",
};
var CONFIG_OPTIONS = {
  productCD: "FJS",
  portalCD: "RMC",
  templateID: "2005",
  portalID: 218,
  clientCode: "RMTCO",
  authProvider: "RMC-COR",
  authCookieName_QA: "Auth_QA",
  authCookieName_REG: "Auth_REG",
  authCookieName: "Auth",
  docTypeCd: "JPFL",
  cultureCd: "en-US",
  defaultSkinCd: "FLJ1",
  portalGroup: "OTHER",
  defaultReferrer: 14,
  encryptVisitInfo: false,
  isIntl: "false",
  clientSecretKey: "=",
};
var LoadVisitorJS = function () {
  loadJs(getAssetsUrl() + "/visitor/tracking-v11.js", true, function () {
    trackPageView();
    var includeUserAgent = false;
    var includeGeolocation = true;
    var isRewriteConfigured = true;
    var cookiePath = "/";
    var isRewriteConfiguredWithPath = true;
    try {
      if (window.TS && window.TS.Track) {
        window.TS.Track(
          CONFIG_OPTIONS.productCD,
          CONFIG_OPTIONS.portalCD,
          includeUserAgent,
          includeGeolocation,
          isRewriteConfigured,
          cookiePath,
          isRewriteConfiguredWithPath
        );
      }
    } catch (err) {
      console.log(err);
    }
  });
};
function loadLoginJS() {
  loadJs(getAssetsUrl() + "/signin/scripts/app/login.min.js", true);
}
function getProductName() {
  var productName = "rmc_prd_w_cor";
  if (window.location.href.indexOf("qa.") > -1) {
    productName = "rmc_qua_w_cor";
  } else if (window.location.href.indexOf("reg.") > -1) {
    productName = "rmc_reg_w_cor";
  } else if (window.location.href.indexOf("stg.") > -1) {
    productName = "rmc_stg_w_cor";
  }
  return productName;
}
function loadCoreJS() {
  window.skipGTMCookieConsentLoad = true;
  window.PS = window.PS || {};
  PS.COREJS_PRODUCT_NAME = "rmc_prd_w_cor";
  var _productName = getProductName();
  if (_productName) {
    PS.COREJS_PRODUCT_NAME = _productName;
  }
  loadJs(getAssetsUrl() + "/common/scripts/core.js", true);
}
var readCookie = function (name) {
  var nameEQ = name + "=";
  var ca = document.cookie.split(";");
  for (var i = 0; i < ca.length; i++) {
    var c = ca[i];
    while (c.charAt(0) == " ") c = c.substring(1, c.length);
    if (c.indexOf(nameEQ) == 0) return c.substring(nameEQ.length, c.length);
  }
  return null;
};

function localStorageGetItem(key) {
  let result = "";
  try {
    if (typeof window === "object" && window.localStorage) {
      result = window.localStorage.getItem(key);
    }
    return result;
  } catch (error) {
    // Empty catch block
    // This catch block intentionally left empty
  }
  return result;
}

function localStorageSetItem(key, value) {
  try {
    if (typeof window === "object" && window.localStorage) {
      window.localStorage.setItem(key, value);
    }
  } catch (error) {
    // Empty catch block
    // This catch block intentionally left empty
  }
}

function localStorageRemoveItem(key) {
  try {
    if (typeof window === "object" && window.localStorage) {
      window.localStorage.removeItem(key);
    }
  } catch (error) {
    // Empty catch block
    // This catch block intentionally left empty
  }
}

function getSuperEventProps() {
  try {
    var userStatus = {
      IsUserLoggedIn: false,
      User: {
        UserId: "",
        Role: "0",
      },
    };
    if (readCookie(_CONSTANTS.USER_STATUS)) {
      userStatus = JSON.parse(readCookie(_CONSTANTS.USER_STATUS));
    }
    var superProperty = {
      userId: userStatus.User.UserId,
      visitId: readCookie(_CONSTANTS.VSUID),
      "Login Status": userStatus.IsUserLoggedIn ? "TRUE" : "FALSE",
      "Subscription Status": localStorageGetItem("subscriptionStatus")
        ? localStorageGetItem("subscriptionStatus")
        : "FALSE",
      "Payment Status": localStorageGetItem("paymentStatus")
        ? localStorageGetItem("paymentStatus")
        : "Not Started",
      time: new Date().toISOString(),
    };
    return superProperty;
  } catch (e) {
    console.error("Error while getting superProperty", e);
    return {
      error: "superProperty",
      visitId: "",
    };
  }
}
function track(eventName, eventProps) {
  if (!eventProps) {
    eventProps = {};
  }
  var superProps = getSuperEventProps();
  eventProps = eventProps || {};
  if (eventName && eventName.toLowerCase() != "identify") {
    eventProps = { ...eventProps, ...superProps };
    if (window?.document)
      eventProps = { ...eventProps, referrer: document.referrer };
  } else if (eventName && eventName.toLowerCase() == "identify") {
    //Remmove below keys from event props those are not required and consider case as well
    var keysToRemove = [
      "userId",
      "visitId",
      "Login Status",
      "time",
      "Referrer",
      "Job Type",
    ];
    keysToRemove.forEach((key) => {
      Object.keys(eventProps).forEach((prop) => {
        if (prop.toLowerCase() === key.toLowerCase()) {
          delete eventProps[prop];
        }
      });
    });
  }
  if (window.location.href.indexOf("local.") > -1) {
    console.log(eventName, eventProps, new Date());
    return;
  }
  if (window.TrackEvents && window.analytics && superProps.visitId) {
    window.TrackEvents(eventName, eventProps, eventProps.userId);
  } else {
    setTimeout(function () {
      track(eventName, eventProps);
    }, 100);
  }
}
var trackPageView = function () {
  var objToSend = { "Page Type": "Product" };
  track("page", objToSend);
};
var isURLContains = function (str) {
  var currentURL = window.location.href;
  if (str && currentURL.indexOf(str.toLowerCase()) > -1) {
    return true;
  }
  return false;
};
var applyhack = function () {
  //Code here to apply hack test
};
(function () {
  loadCoreJS();
  LoadVisitorJS();
  //loadGTM();
  loadLoginJS();
  applyhack();
})();
