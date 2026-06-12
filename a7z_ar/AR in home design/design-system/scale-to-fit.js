/* =====================================================================
   OPTIC AR HUD · Scale-to-Fit 适配脚本 v1.0
   ---------------------------------------------------------------------
   将 1920×1080 固定画布等比缩放至视口，并居中。
   强制使用：每个 screens/*.html 必须内联（一字不改）。
   依赖：DOM 内有 <div id="stage">（即 .stage 容器）。
   ===================================================================== */

(function(){
  var stage = document.getElementById('stage');
  if(!stage) return;
  function fit(){
    var s  = Math.min(window.innerWidth/1920, window.innerHeight/1080);
    var tx = (window.innerWidth  - 1920 * s) / 2;
    var ty = (window.innerHeight - 1080 * s) / 2;
    stage.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + s + ')';
  }
  window.addEventListener('resize', fit);
  fit();
})();
