import * as pdfjsLib from "/vendor/pdfjs/pdf.min.mjs";

pdfjsLib.GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.mjs";

/**
 * Interactive PDF.js viewer supporting instant jump-to-page citations & quote evidence banner.
 */
export function createPdfViewer({ canvas, pageLabel, quoteBanner, prevBtn, nextBtn }) {
  let pdfDoc = null;
  let currentPage = 1;
  let currentScale = 1.25;
  let rendering = false;

  async function renderPage(num) {
    if (!pdfDoc || rendering) return;
    rendering = true;
    try {
      const clamped = Math.max(1, Math.min(num, pdfDoc.numPages));
      currentPage = clamped;
      const page = await pdfDoc.getPage(clamped);
      const viewport = page.getViewport({ scale: currentScale });
      const ctx = canvas.getContext("2d");
      canvas.height = viewport.height;
      canvas.width = viewport.width;
      await page.render({ canvasContext: ctx, viewport }).promise;
      pageLabel.textContent = `Page ${currentPage} / ${pdfDoc.numPages}`;
      prevBtn.disabled = currentPage <= 1;
      nextBtn.disabled = currentPage >= pdfDoc.numPages;
    } finally {
      rendering = false;
    }
  }

  prevBtn.addEventListener("click", () => renderPage(currentPage - 1));
  nextBtn.addEventListener("click", () => renderPage(currentPage + 1));

  return {
    async loadUrl(url, initialPage = 1, httpHeaders = {}) {
      quoteBanner.style.display = "none";
      quoteBanner.textContent = "";
      pdfDoc = await pdfjsLib.getDocument({ url, httpHeaders }).promise;
      await renderPage(initialPage);
    },
    async jumpToPage(pageNum, quote = "") {
      if (!pdfDoc) return;
      await renderPage(pageNum || 1);
      if (quote) {
        quoteBanner.style.display = "block";
        quoteBanner.textContent = `Cited on Page ${pageNum}: "${quote}"`;
      } else {
        quoteBanner.style.display = "none";
      }
    },
    setZoom(delta) {
      currentScale = Math.max(0.8, Math.min(2.2, currentScale + delta));
      renderPage(currentPage);
    },
  };
}
