// =============================================================================
// 2026-09: bases de datos de las encuestas
//
// Antes, en Python (genera los CSV en 2026-09/bd/csv):
//   python3 2026-09/scripts/build/json_to_csv.py 2026-09/pdfs --out 2026-09/bd/csv ///
//       --nomina 2026-09/Nomina_estudiantes_C1yC2.xlsx
//
// Salida en 2026-09/bd/entrega:
//   bd_4_5_tipo_A / _B, bd_5_6_tipo_A / _B, bd_6_7_tipo_A / _B, bd_7_8_tipo_A / _B
//       cada forma en su orden impreso (p1..pN)
//   bd_50_consolidada (4-5 y 5-6) y bd_68_consolidada (6-7 y 7-8)
//       A y B juntas, preguntas en el orden de la forma A (reordenadas en Python con
//       equivalencias.csv); tipo_orig dice qué forma contestó cada estudiante
//   un *_codebook.log por base
// =============================================================================

clear all
set more off

global bd      "/Users/sergiotorres/code/personal/focus/2026-09/bd"
global dos     "$bd/do"
global csv     "$bd/csv"
global entrega "$bd/entrega"
capture mkdir "$entrega"

run "$dos/labels_comunes.do"
run "$dos/programas.do"

// Nómina (una fila por folio)
import delimited "$csv/nomina.csv", clear stringcols(1) encoding(UTF-8) varnames(1)
keep folio rbd nom_est region curso_2026 letra sexo_nom modelo grupo_nom cohorte
tempfile nomina
save `nomina'

// ---- 8 bases: grado x forma, orden impreso ------------------------------------------------
foreach g in 4_5 5_6 6_7 7_8 {
    // 4-5 y 5-6 tienen el mismo texto, igual que 6-7 y 7-8: se reutilizan las etiquetas
    local etiq = cond(inlist("`g'", "4_5", "5_6"), "4_5", "6_7")
    foreach f in A B {
        import delimited "$csv/bd_`g'_`f'.csv", clear stringcols(_all) encoding(UTF-8) varnames(1)
        prep_base `nomina'

        // la forma B imprime primero frecuencia y luego certeza: las etiquetas de valor cambian
        run "$dos/`etiq'_label_general_`f'.do"

        aplicar_correcciones using "$bd/correcciones.csv"

        compress
        save "$entrega/bd_`g'_tipo_`f'.dta", replace
        log using "$entrega/`g'_`f'_codebook.log", replace text
        describe
        codebook
        log close
    }
}

// ---- 2 consolidadas: 50 y 68 preguntas, orden de la forma A ---------------------------------
foreach n in 50 68 {
    local etiq = cond(`n' == 50, "4_5", "6_7")
    local cert = cond(`n' == 50, 31, 49)

    import delimited "$csv/bd_`n'_consolidada.csv", clear stringcols(_all) encoding(UTF-8) varnames(1)
    prep_base `nomina'
    run "$dos/`etiq'_label_general_A.do"
    aplicar_correcciones using "$bd/correcciones.csv", consolidada cert(`cert')

    compress
    save "$entrega/bd_`n'_consolidada.dta", replace
    log using "$entrega/`n'_consolidada_codebook.log", replace text
    describe
    codebook
    log close
}
