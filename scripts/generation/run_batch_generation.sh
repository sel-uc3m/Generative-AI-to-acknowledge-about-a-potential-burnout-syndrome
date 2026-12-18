#!/bin/bash

# Default Task (diagnosis or recommendation)
TASK="diagnosis"

# Parse optional arguments
while [[ "$#" -gt 0 ]]; do
    case $1 in
        --task) TASK="$2"; shift ;;
        *) echo "Unknown parameter passed: $1"; exit 1 ;;
    esac
    shift
done

# Configuration: Models and Temperatures to test (model-native sampling)
MODELS=("gemma4:e4b" "qwen3.5:4b" "granite4:tiny-h" "gemma4:26b")
TEMPERATURES=("native")

# Optional: Limit records for fast testing (0 for all)
LIMIT=0

# Base command based on task
if [ "$TASK" == "recommendation" ]; then
    SCRIPT="scripts/generation/generate_llm_recommendations_outputs.py"
    echo "Starting sequential RECOMMENDATION generation..."
else
    SCRIPT="scripts/generation/generate_llm_diagnosis_outputs.py"
    echo "Starting sequential DIAGNOSIS generation..."
fi
echo "--------------------------------"

for model in "${MODELS[@]}"; do
    for temp in "${TEMPERATURES[@]}"; do
        echo "Running: Model=$model, Temp=$temp"
        
        python3 "$SCRIPT" \
            --model "$model" \
            --temperature "$temp" \
            --limit "$LIMIT"
            
        echo "Finished: Task=$TASK, Model=$model, Temp=$temp"
        echo "--------------------------------"
    done
done

echo "All generations completed."
