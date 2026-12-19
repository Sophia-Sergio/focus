// Programas de la base 2026-09. Se cargan una vez desde general.do.
run "$dos/validacion_rut.do"          // define validate_rut

// ---------------------------------------------------------------------------
// recode_missing: p1..pN llegan como texto ("1".."4" o a/b/c/d) -> numéricas con .a .b .c .d
// ---------------------------------------------------------------------------
capture program drop recode_missing
program define recode_missing
    foreach v of varlist p* {
        quietly {
            gen byte `v'_n = real(`v')
            replace `v'_n = .a if `v' == "a"
            replace `v'_n = .b if `v' == "b"
            replace `v'_n = .c if `v' == "c"
            replace `v'_n = .d if `v' == "d"
            drop `v'
            rename `v'_n `v'
        }
    }
end

// ---------------------------------------------------------------------------
// prep_base: identificación, cruce con la nómina y RUT. Va después de importar el CSV.
//   argumento: archivo temporal con la nómina (ver general.do)
// ---------------------------------------------------------------------------
capture program drop prep_base
program define prep_base
    args nomina

    destring folio_impreso folio_dup grado_form grupo tipo_orig edad sexo n_blank n_double, replace force
    recode_missing

    merge m:1 folio using `nomina', keep(master match) gen(_en_nomina)
    quietly count if _en_nomina == 1
    display as text "Encuestas sin folio en la nómina: " r(N)
    gen byte en_nomina = (_en_nomina == 3)
    drop _en_nomina

    // El grupo sale del encabezado impreso; si falta, de la nómina. Se marca la discrepancia.
    gen byte grupo_nom_cod = 1 if grupo_nom == "Control"
    replace grupo_nom_cod = 2 if grupo_nom == "Tratamiento"
    gen byte grupo_discrepa = (!missing(grupo) & !missing(grupo_nom_cod) & grupo != grupo_nom_cod)
    replace grupo = grupo_nom_cod if missing(grupo)
    drop grupo_nom_cod

    // RBD: de la nómina; si no está, del folio impreso (<rbd><curso><letra><n>)
    destring rbd, replace force
    gen rbd_folio = regexs(1) if regexm(folio, "^([0-9]+)[0-9][A-Za-z]")
    destring rbd_folio, replace force
    replace rbd = rbd_folio if missing(rbd)
    drop rbd_folio

    validate_rut rut, generate(valid_rut)
    label values valid_rut valid

    label variable folio "folio. Folio definitivo"
    label variable folio_fuente "folio_fuente. Impreso, escrito a mano o asignado"
    label variable folio_impreso "folio_impreso. 1 = impreso, 0 = escrito a mano o asignado"
    label variable folio_dup "folio_dup. Folio repetido en la base"
    label variable grado_form "grado_form. Rango de grado del encabezado"
    label variable grupo "grupo. Control o Tratamiento"
    label variable tipo_orig "tipo_orig. Forma que contestó el estudiante (A o B)"
    label variable nombre "nombre. Nombre escrito en la encuesta"
    label variable rut "rut. RUT escrito en la encuesta"
    label variable edad "edad. Edad"
    label variable sexo "sexo. Sexo estudiante"
    label variable fecha "fecha. Fecha toma de encuesta"
    label variable colegio "colegio. Establecimiento (carpeta de extracción)"
    label variable carpeta_curso "carpeta_curso. Curso y letra de la carpeta"
    label variable error_code "error_code. Código de los revisores"
    label variable revisar "revisar. Motivos de revisión de la extracción"
    label variable manuscrito "manuscrito. Campos escritos a mano"
    label variable n_blank "n_blank. Preguntas en blanco"
    label variable n_double "n_double. Preguntas con doble marca"
    label variable rbd "rbd. RBD Establecimiento"
    label variable grupo_discrepa "grupo_discrepa. Grupo del encabezado distinto del de la nómina"
    label variable en_nomina "en_nomina. El folio existe en la nómina"
    label variable nom_est "nom_est. Establecimiento según nómina"
    label variable region "region. Región según nómina"
    label variable curso_2026 "curso_2026. Curso 2026 según nómina"
    label variable letra "letra. Letra del curso según nómina"
    label variable sexo_nom "sexo_nom. Sexo según nómina"
    label variable modelo "modelo. Modelo de intervención según nómina"
    label variable grupo_nom "grupo_nom. Grupo según nómina (Control o Tratamiento)"
    label variable cohorte "cohorte. Cohorte según nómina"
    label variable valid_rut "valid_rut. RUT de la encuesta válido"
    label values en_nomina si_no

    // Toda la metadata al principio; las preguntas p1..pN van al final
    order folio folio_fuente folio_impreso folio_dup en_nomina grado_form grupo grupo_discrepa ///
          tipo_orig rbd nom_est region curso_2026 letra colegio carpeta_curso cohorte modelo ///
          grupo_nom sexo sexo_nom nombre rut valid_rut edad fecha error_code revisar manuscrito ///
          n_blank n_double
    label values grado_form grado_form
    label values grupo grupo
    label values tipo_orig tipo_orig
    label values sexo sexo
    label values grupo_discrepa si_no
    label values folio_impreso si_no
end

// ---------------------------------------------------------------------------
// aplicar_correcciones: aplica correcciones.csv (folio, variable, valor, motivo), si existe.
//   Las preguntas se anotan con la numeración IMPRESA (la de la hoja y la página de revisión).
//   Se aplica a cada base por grado y forma, ANTES de apilar y reordenar las consolidadas.
//   valor: 1-4, .a-.d, o texto para variables de texto (rut, nombre).
// ---------------------------------------------------------------------------
capture program drop aplicar_correcciones
program define aplicar_correcciones
    syntax using/
    capture confirm file `"`using'"'
    if _rc {
        display as text "Sin correcciones (no existe `using')"
        exit
    }
    preserve
    import delimited `"`using'"', clear stringcols(_all) encoding(UTF-8) varnames(1)
    local n = _N
    forvalues i = 1/`n' {
        local f`i' = folio[`i']
        local v`i' = variable[`i']
        local x`i' = valor[`i']
    }
    restore

    local aplicadas 0
    forvalues i = 1/`n' {
        capture confirm variable `v`i''
        if _rc continue
        quietly count if folio == "`f`i''"
        if r(N) == 0 continue
        capture confirm string variable `v`i''
        local es_texto = (_rc == 0)

        if `es_texto' {
            quietly replace `v`i'' = "`x`i''" if folio == "`f`i''"
        }
        else {
            quietly replace `v`i'' = `x`i'' if folio == "`f`i''"
        }
        local ++aplicadas
    }
    display as text "Correcciones con folio en esta base: `aplicadas' de `n'"
end
