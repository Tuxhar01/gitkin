/**
 * Splits the text nodes under `root` into one inline-block span per word, in place.
 * The original text order, spacing and element structure (for example `<em class="kw">`)
 * are kept, so `root.textContent` is unchanged and a screen reader still reads the
 * original sentence. With `mask` each word also gets an overflow-hidden wrapper, for
 * the masked rise used by chapter titles.
 */
export function splitWordsInPlace(root: HTMLElement, opts: { mask?: boolean } = {}): HTMLElement[] {
  const doc = root.ownerDocument;
  const out: HTMLElement[] = [];
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) nodes.push(walker.currentNode as Text);
  for (const node of nodes) {
    const text = node.nodeValue ?? "";
    if (!/\S/u.test(text)) continue;
    const frag = doc.createDocumentFragment();
    for (const part of text.split(/(\s+)/u)) {
      if (part === "") continue;
      if (/^\s+$/u.test(part)) {
        frag.append(doc.createTextNode(part));
        continue;
      }
      const word = doc.createElement("span");
      word.className = "w";
      word.textContent = part;
      if (opts.mask) {
        const mask = doc.createElement("span");
        mask.className = "mask";
        mask.append(word);
        frag.append(mask);
      } else {
        frag.append(word);
      }
      out.push(word);
    }
    node.replaceWith(frag);
  }
  return out;
}
