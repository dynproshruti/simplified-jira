// Drag-and-drop for the board. The server checks every move; if it refuses,
// the card snaps back and a red message is shown at the top of the board.
(function () {
  var board = document.getElementById("board");
  if (!board || typeof Sortable === "undefined") return;
  var csrf = board.dataset.csrf;
  var errorBox = document.getElementById("board-error");

  function showError(message) {
    errorBox.textContent = message;  // textContent: never treated as HTML
    errorBox.classList.remove("d-none");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function snapBack(evt) {
    var ref = evt.from.children[evt.oldIndex] || null;
    evt.from.insertBefore(evt.item, ref);
  }

  document.querySelectorAll(".board-column").forEach(function (col) {
    new Sortable(col, {
      group: { name: "board", put: col.dataset.droppable === "yes" },
      animation: 150,
      sort: false,  // no manual ordering inside a column
      onEnd: function (evt) {
        if (evt.from === evt.to) return;
        errorBox.classList.add("d-none");
        var id = evt.item.dataset.ticketId;
        fetch("/tickets/" + id + "/move", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
          body: JSON.stringify({ column: evt.to.dataset.column }),
        })
          .then(function (resp) {
            return resp.json().catch(function () {
              return { ok: false, error: "The move failed. Please reload the page." };
            });
          })
          .then(function (data) {
            if (data.ok) {
              window.location.reload();  // refresh counts, dates and sorting
            } else {
              snapBack(evt);
              showError(data.error || "That move is not allowed.");
            }
          })
          .catch(function () {
            snapBack(evt);
            showError("Could not reach the server. Please try again.");
          });
      },
    });
  });
})();
