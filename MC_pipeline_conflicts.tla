----------------------- MODULE MC_pipeline_conflicts -----------------------
\* MC_pipeline's comparison on the 3456 worlds of MC_conflicts.
EXTENDS MC_conflicts, TLC

Base == INSTANCE MC_pipeline
SamePipeline == Base!SamePipeline
=============================================================================
