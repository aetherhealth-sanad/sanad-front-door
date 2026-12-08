/**
 * RF-33 UX/wellbeing bug fixes and RF-35 latency checks (TC-33.4..33.9, TC-35.8..35.9).
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { describe, it } from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(__dirname, '..', 'src');
const readSrc = (rel: string) => fs.readFileSync(path.join(SRC, rel), 'utf8');

describe('RF-33 Review & Submit UX fixes', () => {
  it('TC-33.4 & TC-33.5: Review screen maps BMI/smoking to Lifestyle and renders human labels', () => {
    const review = readSrc('pages/ReviewProfileScreen.tsx');
    assert.match(review, /code\.includes\('bmi'\)/);
    assert.match(review, /code\.includes\('body_fat'\)/);
    assert.match(review, /code\.includes\('smoking'\)/);
    assert.match(review, /PATIENT_REPORTED:\s*'You told us'/);
    assert.match(review, /NONE:\s*'None'/);
    assert.match(review, /value = 'No'/);
  });

  it('TC-33.6: Disabled Submit explains why directly beneath the button', () => {
    const review = readSrc('pages/ReviewProfileScreen.tsx');
    assert.match(review, /data-testid="submit-disabled-reason"/);
    assert.match(review, /Check the box above/);
  });

  it('TC-33.7: App hydrates saved psychosocial wellbeing answers for the review screen', () => {
    const app = readSrc('App.tsx');
    const client = readSrc('api/client.ts');
    assert.match(client, /getCasePsychosocial:/);
    assert.match(app, /api\.getCasePsychosocial\(caseId\)/);
    assert.match(app, /setPsychAnswers\(mapped\)/);
  });

  it('TC-33.9: Submit screen uses accurate server-session copy and hides lab stage when no labs', () => {
    const receipt = readSrc('pages/SubmitReceiptScreen.tsx');
    assert.ok(!receipt.includes('Nothing has been sent anywhere'));
    assert.ok(!receipt.includes('This runs locally on your device'));
    assert.match(receipt, /Your answers are checked by the Sanad service for this session/);
    assert.match(receipt, /hasLabs \?/);
  });
});

describe('RF-35 Frontend latency optimizations', () => {
  it('TC-35.8: Staff portals are lazy-loaded with React.lazy', () => {
    const app = readSrc('App.tsx');
    assert.match(app, /const ClinicianPortal = lazy\(/);
    assert.match(app, /const MockFacilityPortal = lazy\(/);
    assert.match(app, /<Suspense/);
  });

  it('TC-35.9: TrackingScreen refresh fetches tracking and state in parallel', () => {
    const tracking = readSrc('pages/TrackingScreen.tsx');
    const refreshBlock = tracking.slice(
      tracking.indexOf('const refresh = async'),
      tracking.indexOf('useEffect(() =>'),
    );
    assert.match(refreshBlock, /Promise\.all\(\[[\s\S]*getTracking\(caseId\)[\s\S]*getCaseState\(caseId\)/);
  });
});
