// Import links are independent of the job-list fetch and its filter controls.
(function () {
  var status = document.getElementById("copy-status");
  document.querySelectorAll(".feed-url[data-path], .feed-url[data-text]").forEach(function (input) {
    var isCommand = !!input.dataset.text;
    var url = isCommand ? input.dataset.text : new URL(input.dataset.path, location.href).href;
    input.value = url;
    input.addEventListener("click", function () { input.select(); });
    var button = input.parentNode.querySelector(".copy");
    button.addEventListener("click", async function () {
      try {
        if (!navigator.clipboard) throw new Error("Clipboard unavailable");
        await navigator.clipboard.writeText(url);
        status.textContent = isCommand ? "Command copied." : "Feed link copied.";
        button.textContent = "Copied";
        var label = isCommand ? "Copy" : "Copy link";
        setTimeout(function () { button.textContent = label; }, 1600);
      } catch (error) {
        input.focus(); input.select();
        status.textContent = (isCommand ? "Command" : "Link") + " selected. Press Ctrl+C or Command+C to copy.";
      }
    });
  });
  document.querySelectorAll("a[data-download]").forEach(function (link) {
    link.href = new URL(link.dataset.download, location.href).href;
  });
})();
