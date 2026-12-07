# the URL for the source data
data_url = https://www.polizei-berlin.eu/Kfzdiebstahl/Kfzdiebstahl.csv
# additional RDF graphs we want to download
blnal_url = https://raw.githubusercontent.com/berlin/lod-vocabulary/main/data/blnal/blnal.ttl
crimevoc_url = https://raw.githubusercontent.com/berlin/lod-vocabulary/main/data/crimevoc/crimevoc.ttl
lorvoc_url = https://raw.githubusercontent.com/berlin/lod-vocabulary/main/data/lorunits/units.ttl
lor_url = https://raw.githubusercontent.com/berlinonline/lod-berlin-lor/main/data/target/lors.ttl

build_rdf: data/temp/all.nt

generate:
	python bin/generate.py

generate+serve_locally:
	python bin/generate.py --site_url http://localhost:8000 --serve

data/temp/blnal.ttl: data/temp
	@echo "download $(blnal_url) ..."
	@echo "writing to $@ ..."
	@curl -s -o $@ "$(blnal_url)"

data/temp/crimevoc.ttl: data/temp
	@echo "download $(crimevoc_url) ..."
	@echo "writing to $@ ..."
	@curl -s -o $@ "$(crimevoc_url)"

data/temp/lorvoc.ttl: data/temp
	@echo "download $(lorvoc_url) ..."
	@echo "writing to $@ ..."
	@curl -s -o $@ "$(lorvoc_url)"

data/temp/lors.ttl: data/temp
	@echo "download $(lor_url) ..."
	@echo "writing to $@ ..."
	@curl -s -o $@ "$(lor_url)"

# These are the current data
data/temp/diebstahl_aus_kfz.csv: data/temp
	@echo "download $(data_url), convert from ISO-8859-1 to UTF-8 and fix delimiter ..."
	@echo "writing to $@ ..."
	@curl -s "$(data_url)" | \
		iconv -f ISO-8859-1 -t UTF-8 | \
		csvformat -d '|' -D ',' - > $@

data/temp/diebstahl_aus_kfz.ttl: data/temp/diebstahl_aus_kfz.csv
	@echo "converting $< to RDF using bin/csv2rdf.py ..."
	@echo "writing to $@ ..."
	@python bin/csv2rdf.py $< > $@

data/test/diebstahl_aus_kfz.ttl: data/test/diebstahl_aus_kfz.csv
	@echo "converting $< to RDF using bin/csv2rdf.py ..."
	@echo "writing to $@ ..."
	@python bin/csv2rdf.py $< > $@

.PHONY: data/target/all.ttl
data/target/all.ttl: data/test/diebstahl_aus_kfz.ttl data/static/observation_sets.ttl void.ttl
	@echo "combining $^ to $@ ..."
	@rdfpipe -o turtle $^ > $@

# This target creates the RDF file that serves as the input to the static site generator.
# All data should be merged in this file. This should include at least the VOID dataset
# description and the actual data.
# If you want to have access to vocabulary labels etc., you also need to include those 
# vocablaries here.
# The target works by merging all prerequisites 
data/temp/all.nt: data/temp void.ttl data/temp/blnal.ttl data/temp/crimevoc.ttl data/temp/lorvoc.ttl data/temp/lors.ttl data/temp/diebstahl_aus_kfz.ttl data/vocab/tfvvoc.ttl data/static/observation_sets.ttl
	@echo "combining $(filter-out $<,$^) to $@ ..."
	@rdfpipe -o ntriples $(filter-out $<,$^) > $@

data/test/all.nt: data/test void.ttl data/temp/blnal.ttl data/temp/crimevoc.ttl data/temp/lorvoc.ttl data/temp/lors.ttl data/test/diebstahl_aus_kfz.ttl data/vocab/tfvvoc.ttl data/static/observation_sets.ttl
	@echo "combining $(filter-out $<,$^) to $@ ..."
	@rdfpipe -o ntriples $(filter-out $<,$^) > $@

# Housekeeping

clean: clean-temp

clean-temp:
	@echo "deleting temp folder ..."
	@rm -rf data/temp

data/temp:
	@echo "creating temp directory ..."
	@mkdir -p data/temp

