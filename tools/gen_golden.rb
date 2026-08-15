#!/usr/bin/env ruby
# Generates reference tab-delimited output from optimus-ep for a .txt logfile.
# Run the result through tools/normalize_golden.py before checking it in, so
# the expectation carries standard csv quoting rather than Ruby CSV's.
# Ruby 3 compat shim: Fixnum was removed in 3.2.
Fixnum = Integer unless defined?(Fixnum)

# Expects optimus-ep cloned into reference/ -- see reference/README.md.
$LOAD_PATH.unshift(File.expand_path('../reference/optimus-ep/lib', __dir__))
require 'optimus'

# TabfileWriter calls CSV.new(io, hash), which Ruby 3 rejects (options are
# keyword args now). Reproduce its behavior directly: header row of column
# names, then each row's values in column order, tab-separated via CSV.
require 'csv'

infile, outfile = ARGV[0], ARGV[1]
File.open(infile, 'rb') do |f|
  reader = Optimus::Reader.new(f, {})
  data = reader.optimus_data
  columns = data.columns
  File.open(outfile, 'w') do |out|
    tsv = CSV.new(out, col_sep: "\t")
    tsv << columns
    data.each do |row|
      tsv << columns.map { |c| row[c] }
    end
  end
end
