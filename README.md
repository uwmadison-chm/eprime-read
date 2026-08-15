# eprime_reader
Readers for files written by PST's E-Prime software

This project intends to produce two things:

* A set of Kaitai structs for reading .edat / .edat2 / .edat3 files
* A python library that will turn both those binary files and nested eprime .txt files into delimited files (or a dataframe -- really the interchange format is probably a list of dicts) 

The structs will get extracted to their own repo. This project will ultimately be the compiled python readers and CLI tools for them.
