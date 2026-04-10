# Release: Guided Activation Funnel v2 (2026-04-01)

## Summary

Rollout of a redesigned activation funnel with progressive profiling, optional SSO, and an updated payments SDK integration.

## Intended benefits

- Higher activation-to-value completion
- Clearer success metrics alignment with Product OKRs

## Known risks (pre-launch)

- Payments SDK bump may interact with older client caches
- Increased client-side work on home/settings may affect low-end devices
- Partial rollout to 35% of users with feature flag `funnel_v2`

## Known issues (monitoring)

- Engineering investigating elevated crash signatures in **Settings** screen on Android 13–14
- Latency regression suspected in **checkout** path under load

## Rollback lever

- Feature flag `funnel_v2` can be disabled to revert UI; payments SDK may require hotfix if flag-off is insufficient
