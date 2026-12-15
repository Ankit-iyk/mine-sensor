const CLASS_LABELS: Record<string, string> = {
  NORMAL: 'Normal',
  BLAST_TRANSIENT: 'Shock',
  SUBSIDENCE_PROGRESSIVE: 'Ground tilting',
  AMBIGUOUS_REVIEW: 'Needs review',
};

export const classLabel = (value?: string): string =>
  value ? (CLASS_LABELS[value] ?? value) : '';

/** Clock time for an ISO timestamp; other text is returned unchanged. */
export const clockTime = (value?: string): string => {
  const parsed = value ? new Date(value) : null;
  return parsed && !Number.isNaN(parsed.getTime())
    ? parsed.toLocaleTimeString([], { hour12: false })
    : (value ?? '');
};
