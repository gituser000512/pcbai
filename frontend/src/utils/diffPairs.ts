export interface ResolvedDiffPair {
  name: string;
  posNet: string;
  negNet: string;
  pinCount: number;
}

/**
 * Resolve differential pairs from configured board metadata first,
 * falling back to standard polarity suffixes (_P/_N, +/-, DP/DM).
 */
export function resolveDifferentialPairs(geometry?: any): ResolvedDiffPair[] {
  if (!geometry) return [];

  const netPins = new Map<string, number>();
  for (const fp of geometry.footprints || []) {
    for (const p of fp.pads || []) {
      if (p.net_name) {
        netPins.set(p.net_name, (netPins.get(p.net_name) || 0) + 1);
      }
    }
  }

  const pairs: ResolvedDiffPair[] = [];
  const configured = (geometry as any).differential_pairs as Array<any> | undefined;
  if (Array.isArray(configured) && configured.length > 0) {
    for (const dp of configured) {
      if (dp.pos_net && dp.neg_net) {
        pairs.push({
          name: dp.name || dp.pos_net,
          posNet: dp.pos_net,
          negNet: dp.neg_net,
          pinCount: dp.pin_count ?? (netPins.get(dp.pos_net) || 0) + (netPins.get(dp.neg_net) || 0),
        });
      }
    }
  }

  if (pairs.length > 0) return pairs;

  const byBase = new Map<string, { pos?: string; neg?: string }>();
  for (const n of netPins.keys()) {
    const m = n.match(/^(.+?)(_P|_N|\+|-|DP|DM)$/i);
    if (!m) continue;
    const base = m[1];
    const suf = m[2].toUpperCase();
    const entry = byBase.get(base) || {};
    if (suf === "_P" || suf === "+" || suf === "DP") entry.pos = n;
    else entry.neg = n;
    byBase.set(base, entry);
  }

  for (const [name, entry] of byBase.entries()) {
    if (entry.pos && entry.neg) {
      pairs.push({
        name,
        posNet: entry.pos,
        negNet: entry.neg,
        pinCount: (netPins.get(entry.pos) || 0) + (netPins.get(entry.neg) || 0),
      });
    }
  }

  return pairs;
}
