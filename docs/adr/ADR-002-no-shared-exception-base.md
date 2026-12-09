# ADR-002: No shared exception base class (yet)

## Status

Accepted — 2026-12. Revisit if a caller needs to catch all Operator 1 errors.

## Context

The codebase defines 18 exception classes, each inheriting bare `Exception`:

```
HTTPError, VerificationError, CLCmfError, BRCvmError, KRDartError,
LLMNonRetryableError, USEdgarError, EUEsefError, JPJquantsError,
TWMopsError, PITClientError, UKCompaniesHouseError, LookAheadError, ...
```

Qlib defines a small hierarchy (`QlibException` and three subclasses). The
question was whether to introduce `Operator1Error` as a common base.

## Decision

**Do not add a base class yet.** Verified: nothing in the codebase catches these
as a family — every handler names the specific class it expects. A base class
with no consumer is structure without a user.

## Consequences

**Positive**

- No speculative abstraction. Each module keeps the error type it actually raises.
- Nothing changes behaviourally.

**Negative**

- A future caller wanting "did *our* code fail, or a third-party library?" has no
  handle. That caller should add the base class *when it exists*, and migrate the
  classes that matter at that point.

## Note on `LookAheadError`

`LookAheadError` carries a real domain meaning (a statement leaked future data)
and takes specific constructor arguments. If a base class is ever introduced it
should remain a distinct type — the PIT guarantee depends on being able to raise
and catch it precisely.
