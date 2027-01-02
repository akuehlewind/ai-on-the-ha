import type { components } from "./generated-api";

type Region = components["schemas"]["Region"];
export type AreaDraft = {
  profile: Region[];
  rotation: number;
  flipHorizontal: boolean;
  flipVertical: boolean;
};

const sameRegion = (a: Region, b: Region) =>
  [...new Set([...Object.keys(a), ...Object.keys(b)])].every(
    (key) => a[key as keyof Region] === b[key as keyof Region],
  );
const sameRegions = (a: Region[], b: Region[]) =>
  a.length === b.length && a.every((area, i) => sameRegion(area, b[i]));
const sameTurn = (a: AreaDraft, b: AreaDraft) =>
  (a.rotation - b.rotation) % 360 === 0 &&
  a.flipHorizontal === b.flipHorizontal &&
  a.flipVertical === b.flipVertical;

/** Whether a person changed what the app loaded, realigned or suggested by itself. */
export function changedByPerson(
  draft: AreaDraft,
  own: AreaDraft,
  suggested: Region[] | undefined,
  open: Region | null,
) {
  return (
    (!!open && !draft.profile.some((area) => sameRegion(area, open))) ||
    !sameTurn(draft, own) ||
    !(
      sameRegions(draft.profile, own.profile) ||
      (!!suggested && sameRegions(draft.profile, suggested))
    )
  );
}
