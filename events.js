(function(){
"use strict";
var queue = [];
var tries = 0;

function canCount(){
  return !!(window.goatcounter && typeof window.goatcounter.count === "function");
}

function send(payload){
  try{
    window.goatcounter.count(payload);
  }catch(e){}
}

function flush(){
  if(!canCount()) return;
  while(queue.length) send(queue.shift());
}

function waitFlush(){
  flush();
  if(queue.length && tries < 24){
    tries += 1;
    setTimeout(waitFlush, 250);
  }
}

function track(path, title){
  if(!path) return;
  var payload = {path: String(path), title: title || String(path), event: true};
  if(canCount()) send(payload);
  else {
    queue.push(payload);
    waitFlush();
  }
}

window.sophiaTrack = track;

function reportOpen(){
  var path = location.pathname || "";
  if(path !== "/report" && path !== "/report/" && path.indexOf("/report/") !== 0) return;
  var prefilled = false;
  try{
    prefilled = new URLSearchParams(location.search).has("course");
  }catch(e){
    prefilled = /(?:^|[?&])course=/.test(location.search || "");
  }
  track(prefilled ? "report-open/prefilled" : "report-open/blank", prefilled ? "Report open prefilled" : "Report open blank");
}

function bind(){
  reportOpen();

  var search = document.getElementById("q");
  if(search){
    var fired = false;
    var timer = null;
    search.addEventListener("input", function(){
      if(fired) return;
      clearTimeout(timer);
      timer = setTimeout(function(){
        if(fired) return;
        if(!String(search.value || "").trim()) return;
        fired = true;
        track("search-used", "Search used");
      }, 450);
    });
  }

  var cat = document.getElementById("fCat");
  if(cat) cat.addEventListener("change", function(){ track("filter-category", "Filter category"); });
  var credits = document.getElementById("fCr");
  if(credits) credits.addEventListener("change", function(){ track("filter-credits", "Filter credits"); });
  var zero = document.getElementById("cbZero");
  if(zero) zero.addEventListener("change", function(){ track("filter-no-writing", "Filter no writing"); });

  var copyView = document.getElementById("copyView");
  if(copyView) copyView.addEventListener("click", function(){ track("copy-link", "Copy link"); });
  var copyPlan = document.getElementById("copyPlan");
  if(copyPlan) copyPlan.addEventListener("click", function(){ track("copy-link", "Copy link"); });
  var printPlan = document.getElementById("printPlan");
  if(printPlan) printPlan.addEventListener("click", function(){ track("planner-print", "Planner print"); });
  var csvPlan = document.getElementById("csvPlan");
  if(csvPlan) csvPlan.addEventListener("click", function(){ track("planner-csv", "Planner CSV"); });
  var updates = document.getElementById("btnUpdates");
  if(updates) updates.addEventListener("click", function(){ track("updates-open", "Updates open"); });

  function plannerOpen(){ track("planner-open", "Planner open"); }
  var tabPlan = document.getElementById("tabPlan");
  if(tabPlan) tabPlan.addEventListener("click", plannerOpen);
  var jumpPlan = document.getElementById("jumpPlan");
  if(jumpPlan) jumpPlan.addEventListener("click", plannerOpen);
  try{
    if(new URLSearchParams(location.search).get("view") === "plan") plannerOpen();
  }catch(e){}

  document.querySelectorAll("#tblStd thead th, #tblLab thead th").forEach(function(th){
    th.addEventListener("click", function(){
      if(th.dataset && th.dataset.k) track("sort-changed", "Sort changed");
    });
  });
  var phoneSort = document.getElementById("phoneSort");
  if(phoneSort) phoneSort.addEventListener("change", function(){ track("sort-changed", "Sort changed"); });
  var phoneLabSort = document.getElementById("phoneLabSort");
  if(phoneLabSort) phoneLabSort.addEventListener("change", function(){ track("sort-changed", "Sort changed"); });

  document.addEventListener("click", function(e){
    var t = e.target;
    if(!t || !t.closest) return;

    var plan = t.closest(".planbtn, a");
    if(plan){
      var label = ((plan.getAttribute("aria-label") || "") + " " + (plan.textContent || "")).toLowerCase();
      if(label.indexOf("add to plan") >= 0 || label.indexOf("+ plan") >= 0 || label.indexOf("add to planner") >= 0){
        track("plan-add", "Plan add");
      }
    }

    var link = t.closest("a");
    if(!link) return;
    var href = link.getAttribute("href") || "";
    var text = (link.textContent || "").trim();
    if(href.indexOf("docs.google.com/forms") >= 0){
      track("report-fallback-google-form", "Report fallback Google Form");
    }
    var note = link.closest("p.note");
    var noteText = note ? (note.textContent || "") : "";
    if(noteText.indexOf("Lecture course:") === 0 || text === "Lecture page"){
      track("lecture-link", "Lecture link");
    }
    if(noteText.indexOf("Lab course:") === 0 || text === "Lab page"){
      track("lab-link", "Lab link");
    }
  }, true);
}

if(document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
else bind();
})();
