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

# Configuration: Models and Temperatures to test
MODELS=("gemma3:4b-it-q4_K_M" "granite4:3b" "ministral-3:3b")
TEMPERATURES=("0.0" "0.3" "0.5")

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
