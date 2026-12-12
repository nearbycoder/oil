// Appended to the pinned bddicken/languages Go distance kernel in a temporary directory.
func main() {
    input, err := os.ReadFile(os.Args[1])
    if err != nil { panic(err) }
    words := strings.Split(string(input), "\n")
    start := time.Now()
    distances := make([]int, 0, len(words)*(len(words)-1)/2)
    for i, first := range words {
        for _, second := range words[i+1:] {
            distances = append(distances, levenshtein(first, second))
        }
    }
    elapsed := time.Since(start).Nanoseconds()
    sum := 0
    for _, d := range distances { sum += d }
    fmt.Println(sum, elapsed)
}
