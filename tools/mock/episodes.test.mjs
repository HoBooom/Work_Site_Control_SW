// Mock 작업 기록(tools/mock/episodes.mjs): 계약(episode.schema.json)대로 쓰고, 사람이 고친 것·결과가 남는다. node --test tools/
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, it } from 'node:test';
import Ajv from 'ajv';
import { createEpisodeWriter } from './episodes.mjs';
import { command, createUnit, proposeCorners, tick } from './machine.mjs';
import { homography } from './geometry.mjs';

const root = new URL('../../', import.meta.url);
const ajv = new Ajv({ strict: true });
ajv.addSchema(JSON.parse(readFileSync(new URL('contracts/schemas/episode.schema.json', root), 'utf8')));
const H = homography([
  { px: [0, 0], mm: [1000, 2000] },
  { px: [1000, 0], mm: [2000, 2000] },
  { px: [1000, 500], mm: [2000, 2500] },
  { px: [0, 500], mm: [1000, 2500] },
]);
const frame = { surface: 'bottom-shell', size: [1000, 500], seam_px: [[100, 250], [500, 240], [900, 230]], H };

describe('Mock 작업 기록', () => {
  it('제안 → 수정 → 승인 → 끝 → 불합격을 계약대로 남긴다', () => {
    const dir = mkdtempSync(join(tmpdir(), 'eps-'));
    try {
      const errs = [];
      const eps = createEpisodeWriter({ dir, site: 'ship-block', validate: ajv.getSchema('episode'), errors: () => ajv.getSchema('episode').errors, log: (s) => errs.push(s) });
      const u = createUnit({ cell: 'spider-1', frame, runMs: 10 });
      proposeCorners(u, [{ id: 'A', found: true, ready: true }]);
      eps.proposed(u, 1000);
      const task = u.taskId;
      const base = { task_id: task, cmd_id: 'c1', operator: 'op-1' };
      for (const [name, body] of [
        ['edit_start', {}],
        ['drag', { frame_id: null, path_px: [[250, 240], [300, 200], [355, 245]] }],
        ['approve', { corner: 'A' }],
      ]) {
        const p = { ...base, ...body, ...(name === 'drag' ? { frame_id: u.frameId } : {}) };
        assert.equal(command(u, name, p, 0).accepted, true, name);
        eps.command(u, name, p, task, 2000);
      }
      tick(u, u.startedAt + 20);
      eps.ran(u, 3000);
      assert.equal(command(u, 'confirm', { ...base, result: 'fail' }, 0).accepted, true);
      eps.command(u, 'confirm', { ...base, result: 'fail' }, task, 4000);
      assert.deepEqual(errs, []);
      const [day] = readdirSync(dir);
      const [folder] = readdirSync(join(dir, day));
      const ep = JSON.parse(readFileSync(join(dir, day, folder, 'episode.json'), 'utf8'));
      assert.ok(ajv.getSchema('episode')(ep));
      assert.equal(ep.outcome, 'fail');
      assert.equal(ep.final.edited, true);
      assert.equal(ep.edits.length, 1);
      assert.deepEqual(ep.check, { state: 'pending' });
      assert.equal(ep.run.ended_ts, 3000);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});
