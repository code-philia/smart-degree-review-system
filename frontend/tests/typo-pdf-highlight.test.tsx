import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PdfOverlay } from '../src/components/paperLint/PdfOverlay';
import { buildAnnotations } from '../src/components/paperLint/geometry';
import type { PaperLintFindingItem } from '../src/components/paperLint/model';

const line = { x1: 40, y1: 120, x2: 340, y2: 140, width: 595, height: 842, page_number: 3 };
const glyph = { ...line, x1: 201, y1: 122, x2: 214, y2: 137 };
const ruleId = 'typo_detection_check';

function typoFinding(characterRects?: typeof glyph[]): PaperLintFindingItem {
  const location = { type: 'pdf_bbox' as const, page_number: 3, bounding_rect: line, rects: [line] };
  return {
    key: 'finding-1',
    index: 0,
    ruleRun: {
      rule_run_id: 'typos', rule_id: ruleId, severity: 'warning', execution_status: 'completed',
      outcome: 'issues_found', findings: [],
    },
    finding: {
      finding_id: 'finding-1', rule_id: ruleId, message: '疑似错别字：实验结杲',
      location: characterRects ? { ...location, character_rects: characterRects } : location,
      anchors: [{ anchor_id: 'typo-1', role: 'source_span', location }],
    },
  };
}

function renderHighlight(finding: PaperLintFindingItem) {
  const onAnchorClick = vi.fn();
  render(<PdfOverlay pageNumber={3} pageWidth={595} pageHeight={842}
    annotations={buildAnnotations([finding])} density="focus"
    activeFindingKey={finding.key} activeAnchorId="typo-1"
    onFindingClick={vi.fn()} onAnchorClick={onAnchorClick} />);
  return { highlight: screen.getByRole('button'), onAnchorClick };
}

it('adds a stronger glyph highlight over the selected typo line and keeps its anchor interactive', () => {
  const { highlight, onAnchorClick } = renderHighlight(typoFinding([
    glyph,
    { ...glyph, page_number: 4 },
    { ...glyph, x2: glyph.x1 },
  ]));
  const rects = highlight.querySelectorAll('rect');
  expect(rects).toHaveLength(2);
  expect(rects[0]).toHaveAttribute('width', '300');
  expect(rects[0]).toHaveAttribute('stroke-opacity', '0.55');
  expect(rects[1]).toHaveAttribute('x', '201');
  expect(rects[1]).toHaveAttribute('y', '122');
  expect(rects[1]).toHaveAttribute('width', '13');
  expect(rects[1]).toHaveAttribute('height', '15');
  expect(Number(rects[1].getAttribute('stroke-width'))).toBeGreaterThan(Number(rects[0].getAttribute('stroke-width')));
  fireEvent.click(rects[1]);
  expect(onAnchorClick).toHaveBeenCalledWith('finding-1', 'typo-1');
});

it('keeps the existing line highlight when a saved typo has no character coordinates', () => {
  const { highlight } = renderHighlight(typoFinding());
  const rects = highlight.querySelectorAll('rect');
  expect(rects).toHaveLength(1);
  expect(rects[0]).toHaveAttribute('width', '300');
  expect(rects[0]).not.toHaveAttribute('stroke-opacity');
});
