(function(){
"use strict";
var KEY = "sophiaindex.welcomeDismissed";
var SESSION_KEY = "sophiaindex.welcomeSeenSession";
var opened = false;

function reportPrefill(){
  var path = location.pathname || "";
  if(path !== "/report" && path !== "/report/" && path.indexOf("/report/") !== 0) return false;
  try{
    return new URLSearchParams(location.search).has("course");
  }catch(e){
    return /(?:^|[?&])course=/.test(location.search || "");
  }
}

function localStore(){
  try{
    var k = "__sophia_ls_test";
    localStorage.setItem(k, "1");
    localStorage.removeItem(k);
    return localStorage;
  }catch(e){
    return null;
  }
}

function sessionStore(){
  try{
    var k = "__sophia_ss_test";
    sessionStorage.setItem(k, "1");
    sessionStorage.removeItem(k);
    return sessionStorage;
  }catch(e){
    return null;
  }
}

function alreadySeen(){
  var local = localStore();
  if(local){
    try{ if(local.getItem(KEY) === "1") return true; }catch(e){}
    return false;
  }
  var session = sessionStore();
  if(session){
    try{ if(session.getItem(SESSION_KEY) === "1") return true; }catch(e){}
  }
  return false;
}

function markDismissed(){
  var local = localStore();
  if(local){
    try{ local.setItem(KEY, "1"); return; }catch(e){}
  }
  var session = sessionStore();
  if(session){
    try{ session.setItem(SESSION_KEY, "1"); }catch(e){}
  }
}

function markSessionSeen(){
  if(localStore()) return;
  var session = sessionStore();
  if(session){
    try{ session.setItem(SESSION_KEY, "1"); }catch(e){}
  }
}

function injectStyle(){
  if(document.getElementById("sophia-welcome-style")) return;
  var style = document.createElement("style");
  style.id = "sophia-welcome-style";
  style.textContent = [
    ".si-welcome-overlay{position:fixed;inset:0;z-index:80;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;padding:16px}",
    ".si-welcome-card{background:var(--panel,#202222);border:1px solid var(--border,#2D2F2F);border-radius:12px;color:var(--text,var(--paper,#E8E8E6));max-width:360px;width:100%;padding:16px 18px;box-shadow:0 12px 40px rgba(0,0,0,.35);font:15px/1.5 system-ui,-apple-system,\"Segoe UI\",Roboto,Helvetica,Arial,sans-serif;text-align:center}",
    ".si-welcome-card p{margin:0 0 22px;text-align:center}",
    ".si-welcome-card button{display:block;margin:0 auto;background:#20B8CD;color:#06282d;border:none;border-radius:999px;font:700 13px system-ui,-apple-system,\"Segoe UI\",Roboto,Helvetica,Arial,sans-serif;min-height:44px;min-width:44px;padding:8px 16px;cursor:pointer}",
    ".si-welcome-card button:focus-visible{outline:2px solid #20B8CD;outline-offset:2px}"
  ].join("");
  document.head.appendChild(style);
}

function show(){
  if(opened || reportPrefill() || alreadySeen()) return;
  opened = true;
  markSessionSeen();
  injectStyle();

  var scrollY = window.scrollY || window.pageYOffset || 0;
  var prevOverflow = document.body.style.overflow;
  var prevPadding = document.body.style.paddingRight;
  var scrollbar = window.innerWidth - document.documentElement.clientWidth;
  var lastFocus = document.activeElement;

  var overlay = document.createElement("div");
  overlay.className = "si-welcome-overlay";
  overlay.id = "sophiaWelcome";

  var card = document.createElement("div");
  card.className = "si-welcome-card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-modal", "true");
  card.setAttribute("aria-labelledby", "sophiaWelcomeText");

  var text = document.createElement("p");
  text.id = "sophiaWelcomeText";
  text.textContent = "Search a course, pick your school, or build a plan.";

  var btn = document.createElement("button");
  btn.type = "button";
  btn.id = "sophiaWelcomeDismiss";
  btn.textContent = "Dismiss";

  card.appendChild(text);
  card.appendChild(btn);
  overlay.appendChild(card);
  document.body.appendChild(overlay);

  document.body.style.overflow = "hidden";
  if(scrollbar > 0) document.body.style.paddingRight = scrollbar + "px";

  function close(){
    if(!overlay.parentNode) return;
    overlay.parentNode.removeChild(overlay);
    document.body.style.overflow = prevOverflow;
    document.body.style.paddingRight = prevPadding;
    window.scrollTo(0, scrollY);
    markDismissed();
    if(typeof window.sophiaTrack === "function") window.sophiaTrack("welcome-dismissed", "Welcome dismissed");
    if(lastFocus && typeof lastFocus.focus === "function"){
      try{ lastFocus.focus(); }catch(e){}
    }
    document.removeEventListener("keydown", onKey, true);
  }

  function onKey(e){
    if(!overlay.parentNode) return;
    if(e.key === "Escape"){
      e.preventDefault();
      close();
      return;
    }
    if(e.key === "Tab"){
      e.preventDefault();
      btn.focus();
    }
  }

  overlay.addEventListener("click", function(e){
    if(e.target === overlay) close();
  });
  btn.addEventListener("click", close);
  document.addEventListener("keydown", onKey, true);
  btn.focus();
}

function boot(){
  if(reportPrefill()) return;
  show();
}

if(document.readyState === "complete") boot();
else window.addEventListener("load", boot);
})();
