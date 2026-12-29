import React from "react";
import { describe, expect, it, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import FormattedMarkdown, { InlineRichText, MathFormula } from "./FormattedContent";

afterEach(() => {
  cleanup();
});

describe("FormattedContent", () => {
  it("renders LaTeX formulas with KaTeX instead of raw backslash strings", () => {
    const { container } = render(
      <MathFormula formula={String.raw`\frac{1}{f} = \frac{1}{v} + \frac{1}{u}`} />
    );

    const katexHtml = container.querySelector(".katex-html");
    expect(container.querySelector(".katex")).toBeTruthy();
    expect(katexHtml).toBeTruthy();
    expect(katexHtml.textContent).not.toContain("\\frac");
  });

  it("renders theta equations cleanly via KaTeX", () => {
    const { container } = render(
      <MathFormula formula={String.raw`\theta_i = \theta_r`} />
    );

    const katexHtml = container.querySelector(".katex-html");
    expect(container.querySelector(".katex")).toBeTruthy();
    expect(katexHtml).toBeTruthy();
    expect(katexHtml.textContent).not.toContain("\\theta");
    expect(katexHtml.textContent).not.toContain("_");
    expect(katexHtml.textContent).toContain("θ");
  });

  it("renders markdown lists, bold, italics, and inline math without raw syntax markers", () => {
    const sampleReply = [
      "Based on the provided materials (specifically **Table 9.2** on **PDF Page 8**), when an object is placed **at infinity** in front of a convex mirror, the image formed at the focus $F$ (behind the mirror) has the following characteristics:",
      "",
      "* **Position of the Image**: At the focus $F$, behind the mirror",
      "* **Size of the Image**: Highly diminished, point-sized",
      "* **Nature of the Image**: Virtual and erect",
      "",
      "*(Reference: Ncert_Light.pdf, PDF Page 8)*",
    ].join("\n");

    const { container } = render(<FormattedMarkdown text={sampleReply} />);

    // Rendered as an actual HTML list with 3 list items
    const listItems = container.querySelectorAll("ul > li");
    expect(listItems.length).toBe(3);

    // Bold and italic elements rendered
    expect(container.querySelectorAll("strong").length).toBeGreaterThanOrEqual(6);
    expect(container.querySelector("em")?.textContent).toContain("Reference: Ncert_Light.pdf, PDF Page 8");

    // Inline math $F$ rendered via KaTeX without literal dollar signs
    expect(container.querySelectorAll(".katex").length).toBeGreaterThanOrEqual(2);
    expect(container.textContent).not.toContain("$F$");
    expect(container.textContent).not.toContain("* **Position");
    expect(container.textContent).not.toContain("*(Reference");
  });

  it("formats single-letter physics subscripts without corrupting filenames", () => {
    const { container } = render(
      <InlineRichText text="Angle equality (θ_i = θ_r) in Ncert_Light.pdf" />
    );

    const subs = container.querySelectorAll("sub");
    expect(subs.length).toBe(2);
    expect(subs[0].textContent).toBe("i");
    expect(subs[1].textContent).toBe("r");
    expect(container.textContent).toContain("Ncert_Light.pdf");
  });

  it("renders markdown tables and headings cleanly", () => {
    const md = [
      "### Mirror Comparison",
      "",
      "| Mirror | Image Nature |",
      "| --- | --- |",
      "| Concave | Real or Virtual |",
      "| Convex | Always Virtual |",
    ].join("\n");

    const { container } = render(<FormattedMarkdown text={md} />);
    expect(container.querySelector("table")).toBeTruthy();
    expect(container.querySelectorAll("th").length).toBe(2);
    expect(container.querySelectorAll("tbody tr").length).toBe(2);
    expect(container.textContent).toContain("Mirror Comparison");
  });
});
