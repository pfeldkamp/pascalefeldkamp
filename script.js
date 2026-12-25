document.querySelectorAll(".copy-btn").forEach(button => {
    button.addEventListener("click", async () => {
        await navigator.clipboard.writeText(button.dataset.copy);

        button.classList.add("copied");

        setTimeout(() => {
            button.classList.remove("copied");
        }, 1500);
    });
});

document.querySelectorAll('a[href^="http"]').forEach(link => {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
});

// Publication thumbnails: show the whole figure on hover, tap or keyboard.
const thumbs = document.querySelectorAll("button.thumb");

if (thumbs.length) {
    const CM = 96 / 2.54;
    const FRAME = 20; // padding and border of the enlarged figure, both sides
    const zoom = document.createElement("div");
    zoom.id = "thumb-zoom";
    zoom.hidden = true;
    document.body.append(zoom);

    let current = null;
    let pointer = "mouse";

    const place = (thumb, figure) => {
        const width = Math.min(10 * CM, document.documentElement.clientWidth * 0.9) - FRAME;
        const height = Math.min(9 * CM, window.innerHeight * 0.42);
        const scale = Math.min(width / figure.naturalWidth, height / figure.naturalHeight);
        figure.width = figure.naturalWidth * scale;
        figure.height = figure.naturalHeight * scale;

        const box = thumb.getBoundingClientRect();
        const right = document.documentElement.clientWidth - zoom.offsetWidth - 8;
        const below = box.bottom + 6;
        const fits = below + zoom.offsetHeight < window.innerHeight;
        zoom.style.left = Math.max(8, Math.min(box.left, right)) + "px";
        zoom.style.top = (fits ? below : Math.max(8, box.top - 6 - zoom.offsetHeight)) + "px";
    };

    const close = () => {
        if (!current) return;
        current.setAttribute("aria-expanded", "false");
        current = null;
        zoom.hidden = true;
    };

    const open = (thumb, tapped) => {
        close();
        current = thumb;
        const figure = new Image();
        figure.alt = "";
        figure.onload = () => {
            if (current !== thumb) return;
            zoom.replaceChildren(figure);
            zoom.classList.toggle("tapped", tapped);
            zoom.hidden = false;
            place(thumb, figure);
        };
        figure.src = thumb.querySelector("img").src;
        thumb.setAttribute("aria-expanded", "true");
    };

    thumbs.forEach(thumb => {
        thumb.addEventListener("pointerenter", event => {
            if (event.pointerType === "mouse") open(thumb, false);
        });
        thumb.addEventListener("pointerleave", event => {
            if (event.pointerType === "mouse") close();
        });
        thumb.addEventListener("click", event => {
            const keyboard = event.detail === 0;
            if (!keyboard && pointer === "mouse") return; // hovering already shows it
            if (current === thumb) close();
            else open(thumb, !keyboard);
        });
        thumb.addEventListener("blur", () => {
            if (current === thumb) close();
        });
    });

    // Close at the end of the tap, so that it does not reach a link underneath.
    zoom.addEventListener("click", close);

    document.addEventListener("pointerdown", event => {
        pointer = event.pointerType;
        if (pointer !== "mouse" && !event.target.closest("button.thumb, #thumb-zoom")) close();
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape") close();
    });
    window.addEventListener("scroll", close, { passive: true });
}
