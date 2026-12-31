## Summary

What user-visible effect does this change have?

## Testing

- [ ] `.\scripts\check.ps1` passes
- [ ] Added or updated tests for the behaviour changed
- [ ] `.\scripts\check.ps1 -Integration` was not run unless the cost was accepted

## Project rules

- [ ] No audio or transcript is written to disk
- [ ] No fallback text-to-speech engine is added
- [ ] Permission and confirmation parsing fails closed
- [ ] No TypeScript source uses `any`; shared shapes are in `types/voice.d.ts`
- [ ] `daemon/auth.py` and `gui/voice_secure.ts` changed together for any proof or auth change
- [ ] The client token is never logged or sent
