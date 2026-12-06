# Decisions and invariants

## A constructive inclusion check

Let L(S) be the set of integer-profile JSON values admitted by a compiled schema S. Backward compatibility means L(old) ⊆ L(new). Forward compatibility reverses the arguments. These definitions apply to wire records before any migration. A projection has a separate proof obligation.

The compiler rejects unknown keywords, undeclared required properties and empty scalar domains. Every node has a constructible inhabitant. This matters for a type mismatch: a value of the writer's type is sufficient evidence only if the writer actually admits a value.

| Writer node | Condition for inclusion in a reader of the same type | Construction on failure |
| --- | --- | --- |
| Closed object | Every reader requirement is required by the writer. Every possible writer field is declared by the reader with an inclusive child domain. | Omit a missing requirement or insert the offending child into a record containing all required writer fields. |
| Array | The item domain is included in the reader's item domain. | Wrap the child witness in a singleton array. The empty array always agrees. |
| Integer | The writer interval lies inside the reader interval, including unbounded endpoints. | Choose a value beyond the offending endpoint and clamp to the writer interval. |
| String | The reader admits every writer string. | Find an excluded enum member. Against a finite reader enum of size k, at least one of k+1 distinct decimal strings is fresh. |
| Null or boolean | Equal types have equal domains. | On a type mismatch, return an inhabitant of the writer. |

By structural induction these conditions are sufficient. Each failed condition constructs an admitted writer value rejected by the reader, making the result exact for this grammar. Paths use JSON Pointer escaping and refer to the full witness. A missing required field is reported at its expected path. A comparison stops after the first conflict per direction. The checker visits corresponding schema nodes, not the Cartesian product of possible records. Witness construction can revisit ancestor subtrees.

## Prove the mapping before opening the output

A projection names every target field it emits. An expression reads the original record, so renames, swaps, and copying a value to multiple fields are order-independent. Dropping an input field is explicit in the sense that it has no output expression. A finite enum map must cover the entire input vocabulary, including enum values absent from a sample dataset. A fallback applies only to absence and must belong to the expression's post-map domain.

Compilation computes output domains and requiredness and checks their inclusion in the target. This abstraction can forget correlations after fan-out and treats a literal boolean as a boolean domain. The target grammar expresses only per-field constraints, so these approximations preserve the acceptance guarantee. An unsafe plan reports its offending target path. Diff witnesses describe wire compatibility; a projection error carries no fabricated source row.

## File publication is the commit point

The reader consumes bounded UTF-8 binary lines, checks the source, evaluates the projection, checks the output and writes compact JSON to a unique sibling temp file. The engine flushes and fsyncs the completed file before closing and replacing the destination. Any ordinary exception removes the staged file. Concurrent successful writers publish complete snapshots with last replacement winning on filesystems supporting atomic replacement. Input files should be stable during a run.

A killed worker may leave a sibling staging file. A retry starts afresh and never consumes it. A reader sees either the preceding destination or the complete replacement. Two process-kill tests pause immediately before and immediately after the real rename boundary. File fsync alone provides no directory durability guarantee after a machine power loss. Network filesystem semantics and multi-file transactions are outside the contract.

## Independent verification

The runtime uses the Python standard library. Tests use the separately maintained Draft 2020-12 implementation in python-jsonschema. That library validates records; it does not determine schema inclusion. The finite model enumerates every member of its bounded families and computes inclusion by set containment. Hypothesis exercises larger recursive schemas and checks witnesses against the independent implementation. Neither test strategy establishes behavior for unsupported JSON Schema keywords.

The benchmark generates expected output using a direct workload-specific formula before launching the CLI. Byte hashes detect lost, reordered, duplicated or incorrectly mapped records. Process launch, input, validation, serialization, file fsync and replacement are timed. Input generation and the independent hash comparison are outside the timing window.
