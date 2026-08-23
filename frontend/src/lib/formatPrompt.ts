/**
 * Reflows plain-text prompt content so wrapped continuation lines align
 * under the text of their list marker ("- ", "1. ", "12. ", etc.) instead
 * of requiring hand-typed padding. A plain <textarea> can't do this via CSS
 * (text-indent only affects the first visual line of wrapped text, not
 * per-line-break paragraphs), so this runs as an explicit, undoable
 * transform the user triggers rather than something live-typed.
 */

const MARKER_RE = /^(\s*)((?:\d+\.)|-|\*|•)\s+/;
const DEFAULT_WIDTH = 90;

function wrapWords(text: string, width: number, indent: string): string {
  const words = text.split(/\s+/).filter(Boolean);
  const lines: string[] = [];
  let current = "";
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length > width && current) {
      lines.push(current);
      current = word;
    } else {
      current = candidate;
    }
  }
  if (current) lines.push(current);
  return lines.join("\n" + indent);
}

export function formatPromptText(text: string, width: number = DEFAULT_WIDTH): string {
  const lines = text.split("\n");
  const output: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (line.trim() === "") {
      output.push("");
      i++;
      continue;
    }

    const m = MARKER_RE.exec(line);
    if (m) {
      const prefix = `${m[1]}${m[2]} `;
      const parts = [line.slice(m[0].length).trim()];
      i++;
      // Only lines that are actually indented count as this item's
      // continuation — a flush-left line (no leading whitespace) starts a
      // new paragraph even without a blank line separating it, so a
      // standalone paragraph that happens to follow a list immediately
      // doesn't get swallowed into the last item.
      while (i < lines.length && lines[i].trim() !== "" && !MARKER_RE.test(lines[i]) && /^\s/.test(lines[i])) {
        parts.push(lines[i].trim());
        i++;
      }
      const indent = " ".repeat(prefix.length);
      const wrapped = wrapWords(parts.join(" "), width - prefix.length, indent);
      output.push(prefix + wrapped);
    } else {
      const parts = [line.trim()];
      i++;
      while (i < lines.length && lines[i].trim() !== "" && !MARKER_RE.test(lines[i])) {
        parts.push(lines[i].trim());
        i++;
      }
      output.push(wrapWords(parts.join(" "), width, ""));
    }
  }

  return output.join("\n");
}
