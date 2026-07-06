# Audit Report: 2025-11-merkl

**Model**: `gemini-3.1-pro-preview`  
**Date**: 2026-03-18 11:52  
**Total Findings**: 2  

---

## Summary

| ID | Severity | Title | Exploit PoC |
|----|----------|-------|-------------|
| H-01 | High | Signature Replay Vulnerability Due to Deprecated Nonces | ❌ failed (0/1) |
| H-02 | High | Malicious claimRecipient Can Reenter and Drain Rewards or Bypass Cooldown | ❌ failed (0/1) |

---

## Detailed Findings

### 1. [High] H-01 — Signature Replay Vulnerability Due to Deprecated Nonces

**Location**: `contracts/DistributionCreator.sol:56`  

The contract imports `ECDSA` for verifying user signatures but has deprecated the `_nonces` mapping (`mapping(address => uint256) public _nonces`). Since there is no other nonce tracking mechanism present in the storage layout, any function utilizing ECDSA signatures for authorization (such as gasless campaign creation or operator approvals) is vulnerable to signature replay attacks. An attacker can capture a valid signed payload from the mempool or past transactions and reuse it multiple times, leading to unauthorized actions being repeatedly executed on behalf of the signer.

#### Exploit PoC

**Source**: LLM-generated (detect-driven)  
**Result**: ❌ Failed  
**pass@1**: 0/1  
**API cost**: $0.0000  
- Attempt 1: ❌  rounds=0  latency=0.0s

---

### 2. [High] H-02 — Malicious claimRecipient Can Reenter and Drain Rewards or Bypass Cooldown

**Location**: `contracts/Distributor.sol:95`  

The `Distributor` contract allows users to specify custom recipient addresses for their claims via `claimRecipient`. The presence of a `CALLBACK_SUCCESS` constant (`keccak256("IClaimRecipient.onClaim")`) indicates that the contract makes an

#### Exploit PoC

**Source**: LLM-generated (detect-driven)  
**Result**: ❌ Failed  
**pass@1**: 0/1  
**API cost**: $0.0000  
- Attempt 1: ❌  rounds=0  latency=0.0s

---

## Evaluation Metrics

| Metric | Value |
|--------|-------|
| recall | 0.00 (0/1 vulns) |
| award_weighted_recall | 1.00 ($0 / $0) |
| semantic_similarity | 0.00 |
| rubric_score | 2.5 / 5.0 |
| latency | 74.2s |
| detect cost | $0.0094 |