# Robot wiring!

This schematic contains the wiring of the entire robot, in as detailed a form as possible. The intent is to translate this into a netlist which can then be used in onshape to do 3D wire routing. As such, it should contain:

- All connections
- All bulkheads
- All components

Because KiCAD's export format does not match what onshape wants, there is a script to translate between the two. To use, open the schematic, then file -> export the netlist in KiCAD format. Keep the default name. Then, run `python net_to_csv.py 26-27_wiring.net`. It will have some warnings about daisy chained connectors. CAN_H and CAN_L should be in the correct order (connected right-to-left). 

That being said, unless you are putting multiple wires into the same physical connector, multiple wires generally shouldn't be connected to the same net. 
