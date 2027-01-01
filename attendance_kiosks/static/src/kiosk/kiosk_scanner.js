/* Attendance Kiosk - Badge reading with a keyboard wedge scanner or the camera.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict */
/* global T, closeSearch, identifyBadge, isShown, showResult, visitorSignIn */
/* exported cameraAvailable, openCamera, setupKeyboardWedge */
"use strict";

// ── Badge scanners ──────────────────────────────────────────────────────
/*
 * Summary: Read USB and Bluetooth badge scanners, which type the badge ID quickly and
 *          press Enter: keys less than 100 ms apart are collected, and Enter on the
 *          home screen identifies the badge, on the visitor badge screen registers
 *          the visitor. Typing in fields is left alone, except in the name search
 */
function setupKeyboardWedge() {
    let buffer = "";
    let last = 0;
    document.addEventListener("keydown", (ev) => {
        const target = ev.target;
        if (
            target &&
            ((target.tagName === "INPUT" && target.id !== "k-search") ||
                ["TEXTAREA", "SELECT"].includes(target.tagName))
        )
            return;
        const now = Date.now();
        if (now - last > 100) buffer = "";
        last = now;
        if (ev.key === "Enter") {
            if (buffer.length >= 3 && isShown("home")) {
                ev.preventDefault();
                const code = buffer;
                buffer = "";
                closeSearch();
                identifyBadge(code);
            } else if (buffer.length >= 3 && isShown("visitor-badge")) {
                ev.preventDefault();
                visitorSignIn(buffer);
            }
            buffer = "";
        } else if (ev.key.length === 1) {
            buffer += ev.key;
        }
    });
}

/*
 * Summary: Whether the browser can read codes with the camera
 * Return: Boolean
 */
function cameraAvailable() {
    return "BarcodeDetector" in window && Boolean(navigator.mediaDevices);
}

/*
 * Summary: Read a badge with the camera (BarcodeDetector) in a full screen overlay,
 *          four times a second, closing after the first code or after a minute
 * Parameters: onCode - function called with the code read
 */
async function openCamera(onCode) {
    const overlay = $("k-camera");
    const video = $("k-camera-video");
    let stream = null;
    try {
        stream = await navigator.mediaDevices.getUserMedia({
            video: {facingMode: "environment"},
        });
    } catch {
        showResult("error", T("The camera is not available"), []);
        return;
    }

    // Show the camera and look for a code every 250 ms until found, closed or timed out
    const detector = new window.BarcodeDetector();
    overlay.hidden = false;
    video.srcObject = stream;
    await video.play();
    let active = true;
    const close = () => {
        active = false;
        overlay.hidden = true;
        stream.getTracks().forEach((t) => t.stop());
    };
    $("k-camera-close").onclick = close;
    const scan = async () => {
        if (!active) return;
        try {
            const codes = await detector.detect(video);
            if (codes.length) {
                close();
                onCode(codes[0].rawValue);
                return;
            }
        } catch {
            /* Frame not ready */
        }
        setTimeout(scan, 250);
    };
    scan();
    setTimeout(() => active && close(), 60 * 1000);
}
