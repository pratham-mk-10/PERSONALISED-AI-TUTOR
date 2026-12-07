import React from "react";
import katex from "katex";
import "katex/dist/katex.min.css";

/**
 * Shared human-readable Markdown + KaTeX math rendering utilities for LLM outputs.
 *
 * Exports:
 *  - MathFormula: Renders standalone or inline LaTeX equations via KaTeX.
 *  - InlineRichText: Renders inline markdown (**bold**, *italic*, `code`, links),
 *    delimited math ($...$, \(...\)), bare LaTeX commands, and physics subscripts/superscripts.
 *  - FormattedMarkdown: Renders full multi-line LLM responses (headings, paragraphs,
 *    bullet/numbered lists, tables, blockquotes, code blocks, display math $$...$$).
 */

const KNOWN_LATEX_CMD_RE =
  /\\(?:frac|dfrac|tfrac|sqrt|theta|alpha|beta|gamma|delta|lambda|mu|pi|sigma|omega|Delta|Sigma|Omega|angle|sin|cos|tan|csc|sec|cot|log|ln|times|cdot|div|pm|mp|approx|neq|ne|leq|le|geq|ge|infty|degree|circ|rightarrow|leftarrow|Rightarrow|text|mathrm|mathbf|left|right)\b/;

/**
 * Normalizes a LaTeX string by stripping outer math delimiters and fixing
 * common LLM escaping quirks (e.g. double-escaped commands in JSON strings).
 */
export function normalizeLatex(raw) {
  if (raw == null) return "";
  let s = String(raw).trim();
  if (!s) return "";

  // Strip outer \[...\], \(...\), $$...$$, or $...$ if the whole string is wrapped
  if (
    (s.startsWith("$$") && s.endsWith("$$") && s.length > 4) ||
    (s.startsWith("\\[") && s.endsWith("\\]") && s.length > 4) ||
    (s.startsWith("\\(") && s.endsWith("\\)") && s.length > 4)
  ) {
    s = s.slice(2, -2).trim();
  } else if (s.startsWith("$") && s.endsWith("$") && s.length > 2 && !s.slice(1, -1).includes("$")) {
    s = s.slice(1, -1).trim();
  }

  // Collapse accidental double backslashes before known LaTeX commands
  s = s.replace(
    /\\\\(frac|dfrac|tfrac|sqrt|theta|alpha|beta|gamma|delta|lambda|mu|pi|sigma|omega|Delta|Sigma|Omega|angle|sin|cos|tan|quad|qquad|text|mathrm|mathbf|times|cdot|div|pm|approx|neq|le|leq|ge|geq|infty|circ|left|right)\b/g,
    "\\$1"
  );

  // Convert common Unicode math symbols into clean LaTeX for uniform KaTeX typography
  s = s
    .replace(/θ/g, "\\theta ")
    .replace(/α/g, "\\alpha ")
    .replace(/β/g, "\\beta ")
    .replace(/γ/g, "\\gamma ")
    .replace(/λ/g, "\\lambda ")
    .replace(/μ/g, "\\mu ")
    .replace(/π/g, "\\pi ")
    .replace(/Δ/g, "\\Delta ")
    .replace(/∠/g, "\\angle ")
    .replace(/×/g, "\\times ")
    .replace(/÷/g, "\\div ")
    .replace(/±/g, "\\pm ")
    .replace(/≈/g, "\\approx ")
    .replace(/≠/g, "\\neq ")
    .replace(/≤/g, "\\leq ")
    .replace(/≥/g, "\\geq ")
    .replace(/∞/g, "\\infty ")
    .replace(/°/g, "^\\circ ");

  return s.trim();
}

function renderKatexHtml(latex, displayMode = false) {
  const cleaned = normalizeLatex(latex);
  if (!cleaned) return "";
  try {
    return katex.renderToString(cleaned, {
      displayMode,
      throwOnError: false,
      strict: false,
      trust: false,
    });
  } catch {
    return "";
  }
}

/**
 * Renders a mathematical formula with KaTeX.
 * Automatically handles raw LaTeX (with or without $ delimiters) as well as plain equations.
 */
export function MathFormula({ formula, displayMode = true, style = {} }) {
  if (!formula) return null;
  const raw = String(formula).trim();
  if (!raw) return null;

  // If the formula contains multiple parts separated by prose words outside \text{},
  // or looks like a clean LaTeX/algebraic formula, KaTeX handles it directly.
  const html = renderKatexHtml(raw, displayMode);
  if (!html) {
    return <span style={style}>{raw}</span>;
  }

  const Tag = displayMode ? "div" : "span";
  return (
    <Tag
      className={displayMode ? "katex-display-wrap" : "katex-inline-wrap"}
      style={{
        overflowX: displayMode ? "auto" : "visible",
        overflowY: "hidden",
        maxWidth: "100%",
        lineHeight: displayMode ? 1.5 : "inherit",
        ...style,
      }}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

/**
 * Tokenizes inline text into code spans, delimited math ($...$, \(...\)),
 * bold/italic markdown, links, bare LaTeX fragments, and single-char subscripts/superscripts.
 */
function parseInlineTokens(text, keyPrefix = "in", tone = "dark") {
  if (!text) return [];
  const str = String(text);
  const theme = tone === "light" ? lightInlineStyles : darkInlineStyles;

  // Order matters: code first, then delimited math, then links, bold+italic, bold, italic,
  // bare LaTeX commands, and finally simple physics sub/superscripts like θ_i or 10^8.
  const inlineRegex =
    /(`[^`\n]+`|\$(?!\s)([^$\n]+?)(?<!\s)\$|\\\((.+?)\\\)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|\*\*\*(?!\s)([^*\n]+?)(?<!\s)\*\*\*|\*\*(?!\s)([^*\n]+?)(?<!\s)\*\*|(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])|(\\(?:frac|dfrac|tfrac|sqrt)\{[^{}]*\}\{[^{}]*\}|\\(?:frac|dfrac|tfrac|sqrt)\{[^{}]*\}|\\(?:theta|alpha|beta|gamma|delta|lambda|mu|pi|angle|sin|cos|tan|times|cdot|approx|neq|leq|le|geq|ge|infty)(?:_[A-Za-z0-9]+|\^\{?[A-Za-z0-9\-]+\}?)?)|(?<![A-Za-z0-9_])([A-Za-zθφαλμπΔ])_([A-Za-z0-9]{1,3})(?![A-Za-z0-9_])|([A-Za-z0-9\)\]])\^(?:\{(-?[A-Za-z0-9+\-]+)\}|(-?\d+)))/g;

  const nodes = [];
  let lastIdx = 0;
  let match;
  let partIdx = 0;

  while ((match = inlineRegex.exec(str)) !== null) {
    if (match.index > lastIdx) {
      nodes.push(str.slice(lastIdx, match.index));
    }

    const full = match[0];
    const key = `${keyPrefix}-${partIdx++}`;

    if (full.startsWith("`") && full.endsWith("`")) {
      nodes.push(
        <code key={key} style={theme.inlineCode}>
          {full.slice(1, -1)}
        </code>
      );
    } else if (match[2] !== undefined) {
      // $...$ inline math (avoid treating currency like "$5 and $10" as math if pure digits)
      const inner = match[2];
      if (/^\d+(?:\.\d+)?$/.test(inner.trim())) {
        nodes.push(full);
      } else {
        const html = renderKatexHtml(inner, false);
        nodes.push(
          html ? (
            <span
              key={key}
              style={theme.inlineMath}
              dangerouslySetInnerHTML={{ __html: html }}
            />
          ) : (
            inner
          )
        );
      }
    } else if (match[3] !== undefined) {
      // \(...\) inline math
      const html = renderKatexHtml(match[3], false);
      nodes.push(
        html ? (
          <span
            key={key}
            style={theme.inlineMath}
            dangerouslySetInnerHTML={{ __html: html }}
          />
        ) : (
          match[3]
        )
      );
    } else if (match[4] !== undefined && match[5] !== undefined) {
      // [label](url)
      nodes.push(
        <a
          key={key}
          href={match[5]}
          target="_blank"
          rel="noopener noreferrer"
          style={styles.link}
        >
          {parseInlineTokens(match[4], `${key}-a`, tone)}
        </a>
      );
    } else if (match[6] !== undefined) {
      // ***bold italic***
      nodes.push(
        <strong key={key} style={theme.bold}>
          <em>{parseInlineTokens(match[6], `${key}-bi`, tone)}</em>
        </strong>
      );
    } else if (match[7] !== undefined) {
      // **bold**
      nodes.push(
        <strong key={key} style={theme.bold}>
          {parseInlineTokens(match[7], `${key}-b`, tone)}
        </strong>
      );
    } else if (match[8] !== undefined) {
      // *italic*
      nodes.push(
        <em key={key} style={theme.italic}>
          {parseInlineTokens(match[8], `${key}-i`, tone)}
        </em>
      );
    } else if (match[9] !== undefined) {
      // Bare LaTeX command without $...$ delimiters
      const html = renderKatexHtml(match[9], false);
      nodes.push(
        html ? (
          <span
            key={key}
            style={theme.inlineMath}
            dangerouslySetInnerHTML={{ __html: html }}
          />
        ) : (
          match[9]
        )
      );
    } else if (match[10] !== undefined && match[11] !== undefined) {
      // Simple single-char subscript e.g. θ_i, n_1, h_o
      nodes.push(
        <span key={key} style={{ whiteSpace: "nowrap" }}>
          {match[10]}
          <sub style={styles.sub}>{match[11]}</sub>
        </span>
      );
    } else if (match[12] !== undefined && (match[13] !== undefined || match[14] !== undefined)) {
      // Simple superscript e.g. 10^8, m^-1, x^{2}
      const exp = match[13] ?? match[14];
      nodes.push(
        <span key={key} style={{ whiteSpace: "nowrap" }}>
          {match[12]}
          <sup style={styles.sup}>{exp}</sup>
        </span>
      );
    } else {
      nodes.push(full);
    }

    lastIdx = inlineRegex.lastIndex;
  }

  if (lastIdx < str.length) {
    nodes.push(str.slice(lastIdx));
  }

  return nodes;
}

/**
 * Renders inline Markdown + LaTeX math + subscripts/superscripts cleanly.
 */
export function InlineRichText({ text, tone = "dark" }) {
  if (text == null || text === "") return null;
  return <>{parseInlineTokens(String(text), "irt", tone)}</>;
}

// ──────────────────────────────────────────────────────────────────────────────
// Block-level Markdown + Display Math Parser
// ──────────────────────────────────────────────────────────────────────────────

function isTableSeparator(line) {
  return /^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/.test(line);
}

function splitTableRow(line) {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

function isListLine(line) {
  return /^(\s*)([*\-•]|\d+[.)])\s+(.+)$/.test(line);
}

function isHeadingLine(line) {
  return /^(#{1,4})\s+(.+)$/.test(line);
}

function isBlockquoteLine(line) {
  return /^\s*>\s?(.*)$/.test(line);
}

function isHrLine(line) {
  return /^\s*(?:[-*_]\s*){3,}$/.test(line);
}

function parseListBlock(lines, startIdx, tone = "dark") {
  const items = [];
  let i = startIdx;
  const firstMatch = lines[i].match(/^(\s*)([*\-•]|\d+[.)])\s+(.+)$/);
  const ordered = /^\d+[.)]$/.test(firstMatch[2]);
  const baseIndent = firstMatch[1].length;

  while (i < lines.length) {
    const line = lines[i];
    const m = line.match(/^(\s*)([*\-•]|\d+[.)])\s+(.+)$/);
    if (!m) break;

    const indent = m[1].length;
    const itemOrdered = /^\d+[.)]$/.test(m[2]);

    // Nested sub-list
    if (indent > baseIndent + 1 && items.length > 0) {
      const { node, nextIdx } = parseListBlock(lines, i, tone);
      items[items.length - 1].children.push(node);
      i = nextIdx;
      continue;
    }

    if (indent < baseIndent || (indent === baseIndent && itemOrdered !== ordered)) {
      break;
    }

    items.push({ text: m[3], children: [] });
    i += 1;

    // Continuation indented lines belonging to the same list item
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !isListLine(lines[i]) &&
      !isHeadingLine(lines[i]) &&
      !isBlockquoteLine(lines[i]) &&
      !isHrLine(lines[i]) &&
      !lines[i].trim().startsWith("```") &&
      !lines[i].trim().startsWith("$$") &&
      !lines[i].trim().startsWith("\\[") &&
      /^\s{2,}/.test(lines[i])
    ) {
      items[items.length - 1].text += " " + lines[i].trim();
      i += 1;
    }
  }

  const ListTag = ordered ? "ol" : "ul";
  const node = (
    <ListTag
      key={`list-${startIdx}`}
      style={ordered ? styles.orderedList : styles.bulletList}
    >
      {items.map((item, idx) => (
        <li key={idx} style={styles.listItem}>
          <span>{parseInlineTokens(item.text, `li-${startIdx}-${idx}`, tone)}</span>
          {item.children}
        </li>
      ))}
    </ListTag>
  );

  return { node, nextIdx: i };
}

/**
 * Renders full Markdown + LaTeX math (inline & display) into clean React elements.
 */
export function FormattedMarkdown({ text, tone = "dark", style = {} }) {
  if (text == null || text === "") return null;

  const normalized = String(text).replace(/\r\n/g, "\n");
  const lines = normalized.split("\n");
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    // Blank line
    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block ```
    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      const codeLines = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // skip closing ```
      blocks.push(
        <pre key={`code-${i}`} style={styles.codeBlock}>
          {lang && <div style={styles.codeLang}>{lang}</div>}
          <code>{codeLines.join("\n")}</code>
        </pre>
      );
      continue;
    }

    // Display math block: $$ ... $$ or \[ ... \]
    if (trimmed.startsWith("$$") || trimmed.startsWith("\\[")) {
      const isBracket = trimmed.startsWith("\\[");
      const closeToken = isBracket ? "\\]" : "$$";
      const openLen = 2;

      if (trimmed.length > openLen && trimmed.endsWith(closeToken) && trimmed.indexOf(closeToken, openLen) === trimmed.length - closeToken.length) {
        const inner = trimmed.slice(openLen, -closeToken.length).trim();
        blocks.push(
          <div key={`dmath-${i}`} style={styles.displayMathBox}>
            <MathFormula formula={inner} displayMode={true} />
          </div>
        );
        i += 1;
        continue;
      }

      const mathLines = [trimmed.slice(openLen)];
      i += 1;
      while (i < lines.length) {
        const curr = lines[i].trim();
        if (curr.endsWith(closeToken)) {
          mathLines.push(curr.slice(0, -closeToken.length));
          i += 1;
          break;
        }
        mathLines.push(lines[i]);
        i += 1;
      }
      blocks.push(
        <div key={`dmath-${i}`} style={styles.displayMathBox}>
          <MathFormula formula={mathLines.join("\n")} displayMode={true} />
        </div>
      );
      continue;
    }

    // Bare display LaTeX line like "\frac{1}{f} = \frac{1}{v} + \frac{1}{u}" on its own line
    if (
      !trimmed.includes("$") &&
      KNOWN_LATEX_CMD_RE.test(trimmed) &&
      trimmed.startsWith("\\") &&
      !trimmed.startsWith("\\(")
    ) {
      blocks.push(
        <div key={`bmath-${i}`} style={styles.displayMathBox}>
          <MathFormula formula={trimmed} displayMode={true} />
        </div>
      );
      i += 1;
      continue;
    }

    // Horizontal rule
    if (isHrLine(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} style={styles.hr} />);
      i += 1;
      continue;
    }

    // Headings (# .. ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const headingStyle =
        level === 1
          ? styles.h1
          : level === 2
          ? styles.h2
          : level === 3
          ? styles.h3
          : styles.h4;
      blocks.push(
        <div key={`h-${i}`} style={{ ...headingStyle, ...(tone === "light" ? { color: "#0F172A" } : {}) }}>
          {parseInlineTokens(headingMatch[2], `h-${i}`, tone)}
        </div>
      );
      i += 1;
      continue;
    }

    // Markdown table
    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(lines[i]);
      i += 2; // skip header and separator
      const rows = [];
      while (i < lines.length && lines[i].trim().includes("|") && lines[i].trim() !== "") {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div key={`tbl-${i}`} style={styles.tableWrap}>
          <table style={styles.table}>
            <thead>
              <tr>
                {headers.map((h, hIdx) => (
                  <th key={hIdx} style={styles.th}>
                    {parseInlineTokens(h, `th-${i}-${hIdx}`, tone)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={rIdx} style={rIdx % 2 === 1 ? styles.trAlt : undefined}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx} style={styles.td}>
                      {parseInlineTokens(row[cIdx] ?? "", `td-${i}-${rIdx}-${cIdx}`, tone)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote
    if (isBlockquoteLine(line)) {
      const quoteLines = [];
      const startIdx = i;
      while (i < lines.length && isBlockquoteLine(lines[i])) {
        quoteLines.push(lines[i].replace(/^\s*>\s?/, ""));
        i += 1;
      }
      blocks.push(
        <blockquote key={`bq-${startIdx}`} style={styles.blockquote}>
          <FormattedMarkdown text={quoteLines.join("\n")} tone={tone} />
        </blockquote>
      );
      continue;
    }

    // Bullet or numbered list
    if (isListLine(line)) {
      const { node, nextIdx } = parseListBlock(lines, i, tone);
      blocks.push(node);
      i = nextIdx;
      continue;
    }

    // Regular paragraph: collect consecutive plain lines
    const paraLines = [];
    const startIdx = i;
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !isHeadingLine(lines[i].trim()) &&
      !isListLine(lines[i]) &&
      !isBlockquoteLine(lines[i]) &&
      !isHrLine(lines[i].trim()) &&
      !lines[i].trim().startsWith("```") &&
      !lines[i].trim().startsWith("$$") &&
      !lines[i].trim().startsWith("\\[") &&
      !(
        lines[i].trim().includes("|") &&
        i + 1 < lines.length &&
        isTableSeparator(lines[i + 1])
      )
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }

    blocks.push(
      <p key={`p-${startIdx}`} style={styles.paragraph}>
        {paraLines.map((pLine, pIdx) => (
          <React.Fragment key={pIdx}>
            {pIdx > 0 && " "}
            {parseInlineTokens(pLine, `p-${startIdx}-${pIdx}`, tone)}
          </React.Fragment>
        ))}
      </p>
    );
  }

  return <div style={{ ...styles.container, ...style }}>{blocks}</div>;
}

const darkInlineStyles = {
  bold: {
    fontWeight: 650,
    color: "#F8FAFC",
  },
  italic: {
    fontStyle: "italic",
    color: "#CBD5E1",
  },
  inlineCode: {
    background: "rgba(255, 255, 255, 0.08)",
    padding: "1px 6px",
    borderRadius: "5px",
    fontSize: "0.9em",
    color: "#93C5FD",
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  inlineMath: {
    display: "inline-block",
    verticalAlign: "baseline",
    padding: "0 2px",
    color: "inherit",
  },
};

const lightInlineStyles = {
  bold: {
    fontWeight: 700,
    color: "#0F172A",
  },
  italic: {
    fontStyle: "italic",
    color: "#334155",
  },
  inlineCode: {
    background: "rgba(15, 23, 42, 0.08)",
    padding: "1px 6px",
    borderRadius: "5px",
    fontSize: "0.9em",
    color: "#1D4ED8",
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  inlineMath: {
    display: "inline-block",
    verticalAlign: "baseline",
    padding: "0 2px",
    color: "inherit",
  },
};

const styles = {
  container: {
    display: "flex",
    flexDirection: "column",
    gap: "8px",
    wordBreak: "break-word",
  },
  paragraph: {
    margin: 0,
    lineHeight: 1.6,
  },
  h1: {
    fontSize: "17px",
    fontWeight: 700,
    color: "#F8FAFC",
    marginTop: "6px",
    marginBottom: "2px",
    lineHeight: 1.35,
  },
  h2: {
    fontSize: "15.5px",
    fontWeight: 700,
    color: "#F8FAFC",
    marginTop: "6px",
    marginBottom: "2px",
    lineHeight: 1.35,
  },
  h3: {
    fontSize: "14.5px",
    fontWeight: 700,
    color: "#93C5FD",
    marginTop: "4px",
    marginBottom: "1px",
    lineHeight: 1.35,
  },
  h4: {
    fontSize: "14px",
    fontWeight: 600,
    color: "#CBD5E1",
    marginTop: "4px",
    marginBottom: "1px",
    lineHeight: 1.35,
  },
  bold: {
    fontWeight: 650,
    color: "#F8FAFC",
  },
  italic: {
    fontStyle: "italic",
    color: "#CBD5E1",
  },
  inlineCode: {
    background: "rgba(255, 255, 255, 0.08)",
    padding: "1px 6px",
    borderRadius: "5px",
    fontSize: "0.9em",
    color: "#93C5FD",
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  inlineMath: {
    display: "inline-block",
    verticalAlign: "baseline",
    padding: "0 2px",
    color: "#F8FAFC",
  },
  displayMathBox: {
    margin: "4px 0",
    padding: "10px 14px",
    borderRadius: "10px",
    backgroundColor: "rgba(59, 130, 246, 0.08)",
    border: "1px solid rgba(59, 130, 246, 0.25)",
    textAlign: "center",
    color: "#FFFFFF",
    overflowX: "auto",
  },
  sub: {
    fontSize: "0.75em",
    verticalAlign: "sub",
    lineHeight: 0,
  },
  sup: {
    fontSize: "0.75em",
    verticalAlign: "super",
    lineHeight: 0,
  },
  link: {
    color: "#60A5FA",
    textDecoration: "underline",
  },
  bulletList: {
    margin: "2px 0",
    paddingLeft: "20px",
    display: "flex",
    flexDirection: "column",
    gap: "6px",
    listStyleType: "disc",
  },
  orderedList: {
    margin: "2px 0",
    paddingLeft: "22px",
    display: "flex",
    flexDirection: "column",
    gap: "6px",
  },
  listItem: {
    lineHeight: 1.55,
    paddingLeft: "2px",
  },
  blockquote: {
    margin: "4px 0",
    padding: "8px 12px",
    borderLeft: "3px solid #3B82F6",
    backgroundColor: "rgba(59, 130, 246, 0.08)",
    borderRadius: "0 8px 8px 0",
    color: "#CBD5E1",
  },
  hr: {
    border: "none",
    borderTop: "1px solid rgba(255, 255, 255, 0.1)",
    margin: "6px 0",
  },
  codeBlock: {
    margin: "4px 0",
    padding: "10px 12px",
    borderRadius: "8px",
    backgroundColor: "rgba(15, 23, 42, 0.85)",
    border: "1px solid rgba(255, 255, 255, 0.08)",
    overflowX: "auto",
    fontSize: "12.5px",
    lineHeight: 1.5,
    color: "#E2E8F0",
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  codeLang: {
    fontSize: "10px",
    textTransform: "uppercase",
    letterSpacing: "0.5px",
    color: "#64748B",
    marginBottom: "4px",
  },
  tableWrap: {
    overflowX: "auto",
    margin: "4px 0",
    borderRadius: "8px",
    border: "1px solid rgba(255, 255, 255, 0.1)",
  },
  table: {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: "13px",
  },
  th: {
    textAlign: "left",
    padding: "8px 10px",
    backgroundColor: "rgba(59, 130, 246, 0.15)",
    color: "#F8FAFC",
    fontWeight: 600,
    borderBottom: "1px solid rgba(255, 255, 255, 0.12)",
  },
  td: {
    padding: "7px 10px",
    color: "#E2E8F0",
    borderBottom: "1px solid rgba(255, 255, 255, 0.06)",
    verticalAlign: "top",
  },
  trAlt: {
    backgroundColor: "rgba(255, 255, 255, 0.02)",
  },
};

export default FormattedMarkdown;
