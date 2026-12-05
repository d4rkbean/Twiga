// Barre de chargement fine en haut de l'écran (style NProgress, sans
// dépendance) : suit les requêtes HTMX et les navigations entre pages.
// - Apparaît seulement après 150 ms : une réponse rapide ne fait pas de flash.
// - Avance par à-coups décroissants (jamais jusqu'à 100 % tant que ça charge).
// - Marque la cible HTMX en aria-busy="true" (voir loading-bar.css) pour
//   l'estomper et y faire courir un reflet pendant l'attente.
// - Ignore le polling (hx-trigger="every …") pour ne pas clignoter en boucle.
(function () {
  var SHOW_DELAY = 150;
  var SAFETY_TIMEOUT = 15000;
  var bar = null;
  var pending = 0;
  var showTimer = null;
  var trickleTimer = null;
  var safetyTimer = null;
  var progress = 0;

  function ensureBar() {
    if (bar) return bar;
    bar = document.createElement("div");
    bar.id = "loading-bar";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-hidden", "true");
    bar.innerHTML = "<div class=\"loading-bar__fill\"></div>";
    document.body.appendChild(bar);
    return bar;
  }

  function setProgress(value) {
    progress = value;
    ensureBar().firstChild.style.transform = "scaleX(" + value + ")";
  }

  function trickle() {
    // Chaque pas couvre une fraction du chemin restant, plafonné à 92 %.
    setProgress(Math.min(0.92, progress + (1 - progress) * 0.12));
  }

  function start() {
    pending += 1;
    if (pending > 1) return;
    clearTimeout(safetyTimer);
    safetyTimer = setTimeout(function () {
      // Filet de sécurité : rien ne doit rester bloqué, ni la barre ni une zone estompée.
      var stuck = busyTargets;
      busyTargets = [];
      stuck.forEach(function (target) { if (target.removeAttribute) target.removeAttribute("aria-busy"); });
      pending = 1;
      done();
    }, SAFETY_TIMEOUT);
    showTimer = setTimeout(function () {
      var el = ensureBar();
      el.classList.remove("is-done");
      el.classList.add("is-active");
      setProgress(0.15);
      trickleTimer = setInterval(trickle, 400);
    }, SHOW_DELAY);
  }

  function done() {
    pending = Math.max(0, pending - 1);
    if (pending > 0) return;
    clearTimeout(showTimer);
    clearTimeout(safetyTimer);
    clearInterval(trickleTimer);
    if (!bar || !bar.classList.contains("is-active")) return;
    setProgress(1);
    bar.classList.add("is-done");
    setTimeout(function () {
      if (pending === 0 && bar) {
        bar.classList.remove("is-active", "is-done");
        setProgress(0);
      }
    }, 300);
  }

  function isPolling(elt) {
    var trigger = elt && elt.getAttribute && elt.getAttribute("hx-trigger");
    return !!trigger && /\bevery\b/.test(trigger);
  }

  // Chaque requête suivie est repérée par sa requête XHR, pas par l'élément
  // qui l'a lancée : quand la réponse remplace cet élément (un formulaire qui
  // se remplace lui-même, comme l'assistant d'import), HTMX renvoie
  // htmx:afterRequest depuis le parent encore présent, avec ce parent comme
  // detail.elt. Suivre l'élément laissait alors la zone en aria-busy (estompée
  // et insensible aux clics) et la barre affichée indéfiniment.
  var busyTargets = [];

  function release(target) {
    if (!target) return;
    var index = busyTargets.indexOf(target);
    if (index !== -1) busyTargets.splice(index, 1);
    // Une même zone peut être visée par deux requêtes : elle reste estompée
    // jusqu'à la fin de la dernière.
    if (busyTargets.indexOf(target) === -1 && target.removeAttribute) target.removeAttribute("aria-busy");
  }

  document.addEventListener("htmx:beforeRequest", function (event) {
    var detail = event.detail || {};
    if (isPolling(detail.elt) || !detail.xhr) return;
    detail.xhr.__lbTracked = true;
    detail.xhr.__lbTarget = detail.target;
    if (detail.target && detail.target.setAttribute) {
      detail.target.setAttribute("aria-busy", "true");
      busyTargets.push(detail.target);
    }
    start();
  });

  function finish(event) {
    var xhr = (event.detail || {}).xhr;
    if (!xhr || !xhr.__lbTracked) return;
    xhr.__lbTracked = false;
    release(xhr.__lbTarget);
    done();
  }
  // afterRequest suffit d'ordinaire ; les autres fins possibles (réseau coupé,
  // délai, requête annulée) sont écoutées aussi, une seule compte grâce au drapeau.
  ["htmx:afterRequest", "htmx:sendError", "htmx:timeout", "htmx:sendAbort"].forEach(function (name) {
    document.addEventListener(name, finish);
  });

  // Navigation classique : clic sur un lien interne (hors nouvel onglet,
  // téléchargement, ancre ou touche modificatrice). Le minuteur de sécurité
  // referme la barre si le « lien » n'a en fait déclenché qu'un téléchargement.
  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = event.target.closest && event.target.closest("a[href]");
    if (!link || link.target === "_blank" || link.hasAttribute("download")) return;
    if (link.hasAttribute("hx-get") || link.hasAttribute("hx-post")) return;
    if (link.origin !== location.origin) return;
    if (link.pathname === location.pathname && link.search === location.search) return;
    start();
  });

  // Retour arrière (bfcache) : repart d'une barre propre.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) { pending = 1; done(); }
  });
})();
