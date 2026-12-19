(function () {
  var progress = document.getElementById("reading-bar");
  var links = Array.prototype.slice.call(document.querySelectorAll(".report-toc a"));
  var sections = links
    .map(function (link) {
      var id = (link.getAttribute("href") || "").replace(/^#/, "");
      return id ? document.getElementById(id) : null;
    })
    .filter(Boolean);

  function updateProgress() {
    if (!progress) return;
    var doc = document.documentElement;
    var max = doc.scrollHeight - window.innerHeight;
    var ratio = max > 0 ? Math.min(1, Math.max(0, window.scrollY / max)) : 0;
    progress.style.width = (ratio * 100).toFixed(2) + "%";
  }

  function setActive(id) {
    links.forEach(function (link) {
      var active = link.getAttribute("href") === "#" + id;
      link.classList.toggle("active", active);
      if (active) {
        link.setAttribute("aria-current", "location");
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }

  if ("IntersectionObserver" in window && sections.length) {
    var visible = new Map();
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            visible.set(entry.target.id, entry.intersectionRatio);
          } else {
            visible.delete(entry.target.id);
          }
        });

        var best = null;
        var bestRatio = -1;
        visible.forEach(function (ratio, id) {
          if (ratio > bestRatio) {
            best = id;
            bestRatio = ratio;
          }
        });

        if (!best && window.scrollY < 240) best = "verdict";
        if (best) setActive(best);
      },
      {
        rootMargin: "-18% 0px -58% 0px",
        threshold: [0.08, 0.2, 0.35, 0.55, 0.75],
      }
    );
    sections.forEach(function (section) {
      observer.observe(section);
    });
  }

  document.querySelectorAll("[data-print]").forEach(function (button) {
    button.addEventListener("click", function () {
      window.print();
    });
  });

  var scheduled = false;
  window.addEventListener(
    "scroll",
    function () {
      if (scheduled) return;
      scheduled = true;
      window.requestAnimationFrame(function () {
        updateProgress();
        scheduled = false;
      });
    },
    { passive: true }
  );
  window.addEventListener("resize", updateProgress);
  updateProgress();
})();
