// Import links are independent of the job-list fetch and its filter controls.
(function () {
  var status = document.getElementById("copy-status");
  document.querySelectorAll(".feed-url[data-path]").forEach(function (input) {
    var url = new URL(input.dataset.path, location.href).href;
    input.value = url;
    input.addEventListener("click", function () { input.select(); });
    var button = input.parentNode.querySelector(".copy");
    button.addEventListener("click", async function () {
      try {
        if (!navigator.clipboard) throw new Error("Clipboard unavailable");
        await navigator.clipboard.writeText(url);
        status.textContent = "Feed link copied.";
        button.textContent = "Copied";
        setTimeout(function () { button.textContent = "Copy link"; }, 1600);
      } catch (error) {
        input.focus(); input.select();
        status.textContent = "Link selected. Press Ctrl+C or Command+C to copy.";
      }
    });
  });
  document.querySelectorAll("a[data-download]").forEach(function (link) {
    link.href = new URL(link.dataset.download, location.href).href;
  });
})();
