# Drafts for upstream reports

Nothing here has been reported. The behavior was reproduced on released
versions only. Before reporting, search the issue tracker, reproduce on the
current maven-resolver branch and add a failing unit test there.

## 1. A system dependency below a losing node replaces a repository artifact

Affects Maven 3.10.3 with Resolver 2.0.27 and default settings. Resolver
1.9.27 has the same code, but its default skipper hides it. With
`aether.dependencyCollector.bf.skipper=false` 1.9.27 shows it too.
Fixture: `system-hides-descriptor` in corpus/scopes-and-cycles.json.

    app -> a:1 -> p:1 -> d:1 (system, /path/lib.jar)
    app -> p:2                                  p:1 loses to p:2
    app -> b:1 -> c:1 -> d:1 (compile) -> x:1

Expected on the compile classpath: a, p:2, b, c, d-1.jar, x-1.jar.
Actual: a, p:2, b, c, lib.jar. No warning is logged about it. The path comes
from a POM that takes no part in the result.

`BfDependencyCollector.ParallelDescriptorResolver` keys its results by
`ArtifactIdUtils.toId(artifact)`, which leaves out the LOCAL_PATH property.
The first request for d:1 comes from the system dependency, so it stores an
empty descriptor whose artifact carries the local path. `processDependency`
then runs `d.setArtifact(descriptorResult.getArtifact())` for the compile
dependency. The `df` collector is not affected. In the reverse order the
system dependency loses its path (`descriptor-hides-system-file`).

A possible fix is to include the local path in the key.

## 2. The df collector adds an artifact that no selected POM declares

Affects both versions with `aether.dependencyCollector.impl=df`, which is not
the default. Fixture: `cycle-child-list-shared`.

    app -> b:1 -> d:2 -> e:1 -> c:1 -> e:2 (cycle), e:1 -> f:2
    app -> c:1 -> e:2, and e:2 has no dependencies

Expected: b:1, d:2, c:1, e:2. Actual with df: also f:2.

Below e:1 the node e:2 closes a cycle and shares the child list of e:1.
`DataPool` stores the child list of c:1 under artifact, repositories,
selector, manager, traverser and filter. The direct c:1 has the same key and
reuses the list, so its e:2 now has the children of e:1. The reuse is only
valid if no cycle node in the list points above c:1.

## 3. 1.9.27 loses a wider scope when a cycle is present

Affects Maven 3.9.16 with Resolver 1.9.27 and default settings. Resolver
2.0.27 orders strongly connected components and does not show it.
Fixture: `cycle-hides-wider-scope`.

    app -> c:2 -> b:1 (runtime)
    app -> c:2 -> f:1 -> b:1 (compile), f:1 -> f:2 (cycle)

b belongs on the compile classpath and is missing there. If f:1 is declared
before b:1, it is present. This may only need a note or a backport of the
`ConflictIdSorter` change.

## 4. The result can depend on thread timing when a version range is involved

Affects Maven 3.10.3 with Resolver 2.0.27 and default settings. 1.9.27 shows
it with `aether.dependencyCollector.bf.skipper=false`. Fixtures:
`range-answer-race` and `range-leaks-into-plain-version`.

    app -> p:2, app -> a:1 -> p:1 -> x:[2,3]     p:1 loses to p:2
    app -> x:1
    app -> b:1 -> q:1 -> x:2

x:1 is a direct dependency and should win. 200 copies of this project in one
build gave x:1 in 172 cases and x:2 in 28. With one more step, b -> q -> r ->
x:2, all 200 copies gave x:2.

`ParallelDescriptorResolver.cacheVersionRangeDescriptor` stores the result
for [2,3] also under x:2 and x:3, on a worker thread. If the plain x:2 is
looked up after that, `createDependencyNode` gives it the version constraint
[2,3]. This hard constraint then rules out x:1 for the whole conflict group.
Two overlapping ranges can also race with each other. One such project
failed with a version conflict in 74 of 120 copies and resolved in 46, with
the skipper off.

A possible fix is to store the extra results with a constraint of their own
version, or to keep them apart from plain requests.

## 5. StackOverflowError after conflict resolution

Affects Maven 3.10.3 with Resolver 2.0.27 and bf in all skipper modes. Fixture:
`cycle-survives-resolution`. It needs a range, a relocation and a cycle.

If a conflict id is processed while none of its nodes is reachable, its winner
is null. `ClassicConflictResolver.State.loser` is false for a null winner, so
nodes that become reachable later all stay, including one that closes a
cycle. `JavaDependencyContextRefiner.transformGraph` then recurses without
end, and the error terminates the whole build.

## 6. bf ignores managed versions below a node that moved to another version

Unconfirmed. Affects 1.9.27 and 2.0.27 with the default collector and every skipper mode, in Maven 3.9.16 and 3.10.3.
Fixtures: `version-relocation-hides-management`, controls `relocation-to-other-artifact-keeps-management` and
`version-relocation-below`.

    app manages x:3
    app -> a:1, relocated to a:2 -> x:1

Expected: a:2, x:3, which is what `aether.dependencyCollector.impl=df` gives. Actual with bf: a:2, x:1.

If only the version changes, `processDependency` sets disableVersionManagement, so that management does not undo the
relocation. `BfDependencyCollector.processDependency` passes the flag on to `doRecurse`, and from there it reaches
`PremanagedDependency.create` for the children of a:2. `DfDependencyCollector.doRecurse` has no such parameter. The
managed scope of x is still applied, and dependencies one level further down are managed again.

It is open whether bf or df is intended. That the two collectors differ is certain.

## 7. A child list collected under another manager is reused

Unconfirmed. Affects 2.0.27 with the transitive manager and bf, skipper `versioned` (the default) or `false`. In Maven
3.10.3 it needs `-Dmaven.resolver.dependencyManagerTransitivity=true`. Fixture: `shared-list-with-other-manager`, control
`single-list-with-other-manager`.

    app -> a:1 -> q:1 -> n:1        q:1 loses to q:2
    app -> q:2
    app -> b:1 -> d:1 -> n:1
    d:1 and n:1 both manage x:2 (as with a common BOM), n:1 -> x:1

The rule of d applies to x, which is two levels below. Expected: x:2, as with df. Actual: x:1.

`BfDependencyCollector.doRecurse` looks into the pool with the manager of the parent (speculativeKey) before it derives
the one of n. For the first n, the manager of its children has the rules of n at its own level, where they do not count
for the children. The manager in force at d has the same rules, so the two are equal, and the second n gets the first
list. The comment there assumes that deriveChildManager returned the same instance.

Whether Maven 4 is affected was not examined.

## 8. Managed exclusions leak to siblings in the transitive manager of 1.9.27

Unconfirmed, and not reachable in Maven 3.9.16, which always uses the classic manager. Seen with the standalone harness.
Fixture: `managed-exclusion-after-sibling`, controls `managed-exclusion-before-sibling` and
`managed-exclusion-without-root-entry`.

    app manages b:1 with exclusion x
    app -> a:1, which manages b:1 with exclusion y
    app -> d:1 -> b:1 -> x, y, z

Expected: y stays below d. Actual: y is gone. With d declared before a it is there.

`TransitiveDependencyManager.deriveChildManager` copies the map of exclusions, not the sets in it. `computeIfAbsent`
returns the set of the parent manager, and `addAll` changes it for all managers that share it. DefaultDependencyManager
has the same code. 2.0.27 creates a new collection.
