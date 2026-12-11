/* Learning-layer client behaviour: anonymous progress, merge prompt and
   progressive enhancement for "Mark complete".  Every operation degrades to a
   normal form submission when JavaScript is unavailable. */
(function () {
  "use strict";

  const STORAGE_KEY = "sdg-learning-progress-v1";
  const DISMISS_KEY = "sdg-learning-merge-dismissed";

  function safeParse(value) {
    try {
      return JSON.parse(value);
    } catch (error) {
      return null;
    }
  }

  function uuid() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      const r = (Math.random() * 16) | 0;
      const v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function readProgress() {
    let data = null;
    try {
      data = safeParse(window.localStorage.getItem(STORAGE_KEY));
    } catch (error) {
      data = null;
    }
    if (!data || typeof data !== "object") {
      data = { client_id: uuid(), items: [] };
    }
    if (!data.client_id) data.client_id = uuid();
    if (!Array.isArray(data.items)) data.items = [];
    return data;
  }

  function writeProgress(data) {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch (error) {
      /* Storage can be blocked in private windows; the page still works. */
    }
  }

  function lessonKey(course, module, lesson) {
    return course + "/" + module + "/" + lesson;
  }

  function hasItem(items, key) {
    return items.some(function (item) {
      return lessonKey(item.course, item.module, item.lesson) === key;
    });
  }

  function addItem(data, course, module, lesson) {
    const key = lessonKey(course, module, lesson);
    if (!hasItem(data.items, key)) {
      data.items.push({
        course: course,
        module: module,
        lesson: lesson,
        completed_at: new Date().toISOString()
      });
    }
  }

  function removeItem(data, key) {
    data.items = data.items.filter(function (item) {
      return lessonKey(item.course, item.module, item.lesson) !== key;
    });
  }

  function csrfToken() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (match) return decodeURIComponent(match[1]);
    const input = document.querySelector("input[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function courseTotals(courseSlug) {
    const links = Array.prototype.slice.call(
      document.querySelectorAll('[data-anon-lesson][data-course-slug="' + courseSlug + '"]')
    );
    const keys = {};
    links.forEach(function (link) {
      keys[
        lessonKey(
          link.dataset.courseSlug,
          link.dataset.moduleSlug,
          link.dataset.lessonSlug
        )
      ] = true;
    });
    return Object.keys(keys);
  }

  function updateCourseProgress() {
    const data = readProgress();
    const completed = {};
    data.items.forEach(function (item) {
      completed[lessonKey(item.course, item.module, item.lesson)] = true;
    });

    document.querySelectorAll("[data-anon-course-progress]").forEach(function (node) {
      const slug = node.dataset.courseSlug;
      const keys = courseTotals(slug);
      const total = keys.length || parseInt(node.dataset.lessonCount || "0", 10);
      const done = keys.filter(function (key) { return completed[key]; }).length;
      const percent = total ? Math.round((done / total) * 100) : 0;
      const bar = node.querySelector(".progress-bar > span");
      if (bar) bar.style.width = percent + "%";
      const labels = node.querySelectorAll(".progress-label span");
      if (labels.length >= 2) {
        labels[0].textContent = percent + "%";
        labels[1].textContent = done + "/" + total;
      }
      node.hidden = false;
    });

    document.querySelectorAll("[data-anon-tick]").forEach(function (tick) {
      const link = tick.closest("a");
      if (!link) return;
      const key = lessonKey(
        link.dataset.courseSlug,
        link.dataset.moduleSlug,
        link.dataset.lessonSlug
      );
      tick.hidden = !completed[key];
    });

    document.querySelectorAll("[data-anon-continue]").forEach(function (link) {
      const first = Array.prototype.slice
        .call(document.querySelectorAll("[data-anon-lesson]"))
        .find(function (candidate) {
          return !completed[
            lessonKey(
              candidate.dataset.courseSlug,
              candidate.dataset.moduleSlug,
              candidate.dataset.lessonSlug
            )
          ];
        });
      if (first && first.getAttribute("href")) link.setAttribute("href", first.getAttribute("href"));
    });

    document.querySelectorAll("#anon-final-link").forEach(function (link) {
      const slug = link.dataset.courseSlug || currentCourseSlug();
      const keys = courseTotals(slug);
      const unlocked = keys.length > 0 && keys.every(function (key) { return completed[key]; });
      link.hidden = !unlocked;
    });

    document.querySelectorAll("[data-anon-progress]").forEach(function (node) {
      const card = node.closest("[data-course-slug]");
      if (!card) return;
      const slug = card.dataset.courseSlug;
      const keys = courseTotals(slug);
      const total = parseInt(card.dataset.lessonCount || "0", 10) || keys.length;
      const done = keys.filter(function (key) { return completed[key]; }).length;
      if (keys.length === 0 && total > 0) {
        // The catalogue does not render every lesson link; count the stored
        // items for that course instead.
        const doneFromStorage = data.items.filter(function (item) {
          return item.course === slug;
        }).length;
        const percent = total ? Math.round((doneFromStorage / total) * 100) : 0;
        const bar = node.querySelector(".progress-bar > span");
        if (bar) bar.style.width = percent + "%";
        const labels = node.querySelectorAll(".progress-label span");
        if (labels.length >= 2) {
          labels[0].textContent = percent + "%";
          labels[1].textContent = doneFromStorage + "/" + total;
        }
        node.hidden = percent === 0;
      } else {
        const percent = total ? Math.round((done / total) * 100) : 0;
        const bar = node.querySelector(".progress-bar > span");
        if (bar) bar.style.width = percent + "%";
        const labels = node.querySelectorAll(".progress-label span");
        if (labels.length >= 2) {
          labels[0].textContent = percent + "%";
          labels[1].textContent = done + "/" + total;
        }
        node.hidden = percent === 0;
      }
    });

    document.querySelectorAll('[role="progressbar"]').forEach(function (track) {
      const span = track.querySelector("span");
      if (!span || !span.style.width) return;
      track.setAttribute("aria-valuenow", parseInt(span.style.width, 10) || 0);
    });
  }

  function currentCourseSlug() {
    const link = document.querySelector("[data-anon-lesson]");
    return link ? link.dataset.courseSlug : "";
  }

  function showMergeBanner() {
    const banner = document.getElementById("merge-progress-banner");
    if (!banner) return;
    const data = readProgress();
    let dismissed = false;
    try {
      dismissed = window.sessionStorage.getItem(DISMISS_KEY) === "1";
    } catch (error) {
      dismissed = false;
    }
    if (data.items.length > 0 && !dismissed) banner.classList.add("is-visible");
  }

  function wireMergeBanner() {
    const banner = document.getElementById("merge-progress-banner");
    if (!banner) return;
    const merge = document.getElementById("merge-progress-button");
    const dismiss = document.getElementById("dismiss-merge-button");
    if (dismiss) {
      dismiss.addEventListener("click", function () {
        banner.classList.remove("is-visible");
        try { window.sessionStorage.setItem(DISMISS_KEY, "1"); } catch (error) {}
      });
    }
    if (merge) {
      merge.addEventListener("click", function () {
        const data = readProgress();
        if (!data.items.length) return;
        merge.disabled = true;
        fetch(banner.dataset.mergeUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken(),
            "X-Requested-With": "XMLHttpRequest"
          },
          body: JSON.stringify({ items: data.items })
        })
          .then(function (response) {
            if (!response.ok) throw new Error("merge failed");
            return response.json();
          })
          .then(function () {
            const remaining = readProgress();
            remaining.items = [];
            writeProgress(remaining);
            window.location.reload();
          })
          .catch(function () {
            merge.disabled = false;
          });
      });
    }
  }

  function wireLessonComplete() {
    const form = document.getElementById("complete-lesson-form");
    if (!form) return;
    const authenticated = form.dataset.authenticated === "1";
    const course = form.dataset.courseSlug;
    const module = form.dataset.moduleSlug;
    const lesson = form.dataset.lessonSlug;

    if (!authenticated && course && module && lesson) {
      const data = readProgress();
      if (hasItem(data.items, lessonKey(course, module, lesson))) {
        const button = form.querySelector("button[type=submit]");
        if (button) {
          const badge = document.createElement("span");
          badge.className = "badge is-complete";
          badge.textContent = "✓";
          button.replaceWith(badge);
        }
        const note = document.getElementById("anon-saved-note");
        if (note) note.hidden = false;
      }
    }

    form.addEventListener("submit", function (event) {
      if (!course || !module || !lesson) return;

      if (!authenticated) {
        event.preventDefault();
        const data = readProgress();
        addItem(data, course, module, lesson);
        writeProgress(data);
        const note = document.getElementById("anon-saved-note");
        if (note) note.hidden = false;
        const button = form.querySelector("button[type=submit]");
        if (button) {
          const badge = document.createElement("span");
          badge.className = "badge is-complete";
          badge.textContent = "✓";
          button.replaceWith(badge);
        }
        updateCourseProgress();
        return;
      }

      // Registered learner: save through the JSON endpoint, then update the
      // visible progress without a full page reload.
      event.preventDefault();
      const button = form.querySelector("button[type=submit]");
      if (button) button.disabled = true;
      fetch(form.action, {
        method: "POST",
        headers: {
          "X-Requested-With": "XMLHttpRequest",
          "Accept": "application/json",
          "X-CSRFToken": csrfToken()
        },
        body: new FormData(form)
      })
        .then(function (response) {
          if (!response.ok) throw new Error("completion failed");
          return response.json();
        })
        .then(function (payload) {
          if (!payload.saved) {
            window.location.reload();
            return;
          }
          const badge = document.createElement("span");
          badge.className = "badge is-complete";
          badge.textContent = "✓";
          if (button) button.replaceWith(badge);
          const progressNode = document.querySelector(".lesson-sidebar [data-anon-course-progress], .lesson-sidebar .progress");
          if (progressNode) {
            const bar = progressNode.querySelector(".progress-bar > span");
            if (bar) bar.style.width = (payload.percent || 0) + "%";
            const track = progressNode.querySelector('[role="progressbar"]');
            if (track) track.setAttribute("aria-valuenow", payload.percent || 0);
            const labels = progressNode.querySelectorAll(".progress-label span");
            if (labels.length >= 2) {
              labels[0].textContent = (payload.percent || 0) + "%";
              labels[1].textContent = payload.completed + "/" + payload.total;
            }
          }
          if (payload.course_complete) window.location.reload();
        })
        .catch(function () {
          if (button) button.disabled = false;
        });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    updateCourseProgress();
    wireLessonComplete();
    showMergeBanner();
    wireMergeBanner();
  });
})();