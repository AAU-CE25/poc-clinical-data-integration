"""Geometry and numerical helpers for illustrative prediction visualizations."""
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def synthetic_burden_surface(index):
    """Illustrative shape whose enclosed volume is proportional to the index.

    This is a geometric visual encoding, not a tumor growth or response model.
    Coordinates are arbitrary and have no patient/anatomical registration.
    """
    theta, phi = np.meshgrid(np.linspace(0, 2*np.pi, 65), np.linspace(0, np.pi, 37))
    radius = 1 + .10*np.sin(3*theta)*np.sin(phi)**2 + .07*np.cos(5*phi)
    scale = (index/100.)**(1/3)
    return (scale * radius * np.sin(phi)*np.cos(theta),
            scale * .82 * radius * np.sin(phi)*np.sin(theta),
            scale * 1.14 * radius * np.cos(phi))



def treatment_spatial_figure(scenarios, chosen, sample, day, show_baseline):
    """Display equal-scale synthetic surfaces in side-by-side Plotly scenes."""
    n = len(chosen)
    fig = make_subplots(rows=1, cols=n, specs=[[{"type":"scene"}]*n],
                        subplot_titles=[f"{name} · day {day}" for name in chosen],
                        horizontal_spacing=.06 if n > 1 else 0)
    baseline = synthetic_burden_surface(100)
    for col,name in enumerate(chosen,1):
        scenario = scenarios[name]
        value = scenario["values"][sample]
        x,y,z = synthetic_burden_surface(value)
        fig.add_trace(go.Surface(x=x,y=y,z=z, surfacecolor=np.zeros_like(x),
            colorscale=[[0,scenario["color"]],[1,scenario["color"]]], showscale=False,
            opacity=.92, name="Illustrative current shape",
            lighting=dict(ambient=.7,diffuse=.8,specular=.18,roughness=.7),
            hovertemplate=f"{name}<br>Day {day}<br>Illustrative index: {value}<extra></extra>"),
            row=1,col=col)
        if show_baseline:
            bx,by,bz = baseline
            # Draw longitude/latitude lines, leaving the interior visible.
            lines = []
            for i in range(4,bx.shape[0]-1,5):
                lines.append((bx[i,:],by[i,:],bz[i,:]))
            for j in range(0,bx.shape[1]-1,8):
                lines.append((bx[:,j],by[:,j],bz[:,j]))
            # Combine the wireframe into one trace per scene.
            coords = [[],[],[]]
            for line in lines:
                for target,axis in zip(coords,line):
                    target.extend(axis.tolist()+[None])
            fig.add_trace(go.Scatter3d(x=coords[0],y=coords[1],z=coords[2], mode="lines",
                line=dict(color="#aab4bf",width=2), opacity=.55,
                name="Synthetic baseline", legendgroup="baseline", showlegend=col==1,
                hoverinfo="skip"),row=1,col=col)
        axis = dict(range=[-1.6,1.6], visible=False)
        fig.update_scenes(xaxis=axis,yaxis=axis,zaxis=axis,
                          aspectmode="cube", camera=dict(eye=dict(x=1.45,y=1.45,z=.85)),
                          row=1,col=col)
    fig.update_layout(height=380,margin=dict(l=4,r=4,t=38,b=8),
        legend=dict(orientation="h",x=0,y=0), uirevision="synthetic-treatment-scenes")
    return fig



def treatment_interval(scenario, spread):
    """Fixed synthetic bounds in percentage points of baseline burden."""
    widths = {"Narrow spread": [0,3,5,6,7,8,9],
              "Wide spread": [0,7,11,15,19,23,27]}[spread]
    values = np.asarray(scenario["values"])
    widths = np.asarray(widths)
    return values - widths, values + widths



def illustrative_spatial_values(x, y, z, pattern):
    """Dimensionless mathematical patterns for visualization research only."""
    if pattern == "Localized":
        return np.exp(-2.2*((x-.35)**2 + (y+.15)**2 + (z-.25)**2))
    if pattern == "Distributed":
        a = np.exp(-1.6*((x+.45)**2 + (y-.1)**2 + (z+.2)**2))
        b = np.exp(-1.6*((x-.45)**2 + (y+.1)**2 + (z-.45)**2))
        return .5*a + .5*b
    raise ValueError("Unknown illustrative pattern")



def spatial_prediction(x,y,z,pattern):
    """Invented local burden estimate (% of local baseline), at hypothetical day 42."""
    return 40 + 40 * illustrative_spatial_values(x,y,z,pattern)



def spatial_prediction_sd(x,y,z,pattern):
    """Invented local prediction SD in percentage points of baseline."""
    if pattern == "Localized":
        weight = .15+.85*np.exp(-3*((x+.35)**2+(y-.2)**2+(z-.25)**2))
    else:
        weight = np.clip(np.sqrt(x*x+y*y+z*z)/1.15,0,1)**2
    return 2 + 18*weight



def native_component_bounds(component):
    """Voxel bounds in RAS, with half-cell padding for mesh correspondence."""
    axes = component["axes"]
    offset = component["offset"]
    low, high = [], []
    for axis,start,n in zip(axes,offset,component["mask"].shape):
        step = float(np.median(np.diff(axis)))
        low.append(float(axis[start]-step/2))
        high.append(float(axis[start+n-1]+step/2))
    bounds = np.asarray([low[::-1],high[::-1]]) * [-1,-1,1]
    return np.stack((bounds.min(axis=0),bounds.max(axis=0)))



def spatial_lesion_components(geometry):
    """Split reconstructed surfaces, retaining native masks only if correspondence is unambiguous."""
    import trimesh
    parts = list(geometry["section_mesh"].split(only_watertight=False))
    if len(parts) <= 1:
        return [geometry]
    parts.sort(key=lambda m: (-len(m.faces), *m.centroid))
    native_bounds = [native_component_bounds(c) for c in geometry["components"]]
    matches = []
    for part in parts:
        bounds = part.bounds*geometry["scale"] + geometry["center"]
        candidates = []
        for i,b in enumerate(native_bounds):
            overlap = np.minimum(bounds[1],b[1])-np.maximum(bounds[0],b[0])
            if np.all(overlap > 0):
                candidates.append(i)
        matches.append(candidates[0] if len(candidates)==1 else None)
    result = []
    for part,match in zip(parts,matches):
        vertices = np.asarray(part.vertices)*geometry["scale"] + geometry["center"]
        lo,hi = vertices.min(axis=0),vertices.max(axis=0)
        center = (lo+hi)/2
        scale = float(np.max(hi-lo)/2)
        if scale <= 0:
            continue
        normalized = (vertices-center)/scale
        mesh = trimesh.Trimesh(vertices=normalized,faces=part.faces,process=False)
        component = geometry["components"][match] if match is not None and matches.count(match)==1 else None
        # A connected mesh can contain multiple surfaces or split a native mask.
        # Avoid attributing a whole native mask to an ambiguous surface component.
        if component is None and not mesh.is_watertight:
            continue
        result.append(dict(geometry, vertices=normalized,faces=np.asarray(part.faces),
                           section_mesh=mesh,mesh_sections_available=bool(mesh.is_watertight),
                           center=center,scale=scale,
                           components=[component] if component is not None else []))
    return result



def spatial_mask(x, y, z, geometry=None):
    if geometry is None:
        return x*x + (y/.8)**2 + (z/1.25)**2 <= 1
    # Plot coordinates are centered, uniformly scaled RAS; native masks use LPS.
    ras = np.stack(np.broadcast_arrays(x,y,z),axis=-1)*geometry["scale"] + geometry["center"]
    lps = ras * [-1,-1,1]
    result = np.zeros(lps.shape[:-1],dtype=bool)
    from vht_linked_viewer import sample_component
    for component in geometry["components"]:
        result |= sample_component(component,lps)
    return result



def mesh_section_segments(geometry, fixed_axis, fixed):
    """Intersect the prepared surface with a display-coordinate plane."""
    import trimesh
    normal = np.eye(3)[fixed_axis]
    return trimesh.intersections.mesh_plane(geometry["section_mesh"],
                                           plane_normal=normal, plane_origin=normal*fixed)



def mesh_section_mask(segments, u, v, ui, vi):
    """Even-odd fill of closed mesh cross-sections, including holes and disjoint regions."""
    u,v = np.broadcast_arrays(u,v)
    inside = np.zeros(u.shape,dtype=bool)
    for segment in segments:
        a,b = segment[:, [ui,vi]]
        # Half-open crossing rule avoids counting shared vertices twice.
        if a[1] == b[1]:
            continue
        crosses = (a[1] > v) != (b[1] > v)
        x_intersection = a[0] + (v-a[1])*(b[0]-a[0])/(b[1]-a[1])
        inside ^= crosses & (u < x_intersection)
    return inside



def spatial_field_figure(pattern, cursor, show_planes=True, geometry=None, mesh_sections=False, uncertainty=False):
    """One synthetic phantom, three sections, common normalized color mapping."""
    field = spatial_prediction_sd if uncertainty else spatial_prediction
    label = "Prediction SD (pp)" if uncertainty else "Predicted burden (% baseline)"
    radii = np.array([1., .8, 1.25])
    grid = np.linspace(-1.35, 1.35, 201 if mesh_sections else 101)
    x0,y0,z0 = cursor
    theta,phi = np.meshgrid(np.linspace(0,2*np.pi,81),np.linspace(0,np.pi,51))
    x = radii[0]*np.sin(phi)*np.cos(theta)
    y = radii[1]*np.sin(phi)*np.sin(theta)
    z = radii[2]*np.cos(phi)
    fig = make_subplots(rows=2, cols=2, specs=[[{"type":"scene"},{"type":"xy"}],[{"type":"xy"},{"type":"xy"}]],
                        subplot_titles=["3D lesion annotation" if geometry is not None else "3D synthetic phantom", "XY section", "XZ section", "YZ section"],
                        horizontal_spacing=.10, vertical_spacing=.14)
    if geometry is None:
        fig.add_trace(go.Surface(x=x,y=y,z=z, surfacecolor=field(x,y,z,pattern),
            customdata=field(x,y,z,pattern),
            coloraxis="coloraxis", showscale=False, opacity=1,
            lighting=dict(ambient=.95,diffuse=.35,specular=.05),
            name="Synthetic surface", hovertemplate=label + ": %{customdata:.1f}<extra></extra>"),
            row=1,col=1)
    else:
        vx,vy,vz = geometry["vertices"].T
        i,j,k = geometry["faces"].T
        values = field(vx,vy,vz,pattern)
        fig.add_trace(go.Mesh3d(x=vx,y=vy,z=vz,i=i,j=j,k=k,
            intensity=values,intensitymode="vertex",coloraxis="coloraxis",showscale=False,
            customdata=values,
            lighting=dict(ambient=.95,diffuse=.35,specular=.05),
            name="Verified lesion geometry · synthetic field",
            hovertemplate=label + ": %{customdata:.1f}<extra></extra>"),row=1,col=1)

    sections = [
        ("XY", 1,2, x0,y0,z0, 0,1,2, "#f4b942"),
        ("XZ", 2,1, x0,z0,y0, 0,2,1, "#36e17b"),
        ("YZ", 2,2, y0,z0,x0, 1,2,0, "#57c4ff"),
    ]
    for name,row,col,u0,v0,fixed,ui,vi,fi,color in sections:
        u,v = np.meshgrid(grid,grid)
        coords = [None,None,None]
        coords[ui],coords[vi],coords[fi] = u,v,np.full_like(u,fixed)
        cx,cy,cz = coords
        segments = None
        if geometry is not None and (mesh_sections or show_planes):
            segments = mesh_section_segments(geometry,fi,fixed)
        if mesh_sections and geometry is not None:
            inside = mesh_section_mask(segments,u,v,ui,vi)
        else:
            inside = spatial_mask(cx,cy,cz,geometry)
        values = np.where(inside, field(cx,cy,cz,pattern), np.nan)
        fig.add_trace(go.Heatmap(x=grid,y=grid,z=values,coloraxis="coloraxis",
            hoverongaps=False, hovertemplate="Coordinates (%{x:.2f}, %{y:.2f})<br>"+label+": %{z:.1f}<extra></extra>"),
            row=row,col=col)
        axis_index = (1 if name=="XY" else 2 if name=="XZ" else 3)
        xref = "x" if axis_index==1 else f"x{axis_index}"
        yref = "y" if axis_index==1 else f"y{axis_index}"
        if show_planes:
            fig.add_shape(type="line", x0=u0,x1=u0,y0=-1.35,y1=1.35,xref=xref,yref=yref,
                          line=dict(color="#e5e7eb",width=1,dash="dot"))
            fig.add_shape(type="line", x0=-1.35,x1=1.35,y0=v0,y1=v0,xref=xref,yref=yref,
                          line=dict(color="#e5e7eb",width=1,dash="dot"))
            if geometry is None:
                # Intersection contour on the synthetic ellipsoid, not a medical segmentation.
                fraction = np.sqrt(max(0.,1-(fixed/radii[fi])**2))
                angle = np.linspace(0,2*np.pi,121)
                ring = [None,None,None]
                ring[ui] = radii[ui]*fraction*np.cos(angle)
                ring[vi] = radii[vi]*fraction*np.sin(angle)
                ring[fi] = np.full_like(angle,fixed)
                fig.add_trace(go.Scatter3d(x=ring[0],y=ring[1],z=ring[2],mode="lines",
                    line=dict(color=color,width=5),name=f"{name} section",hoverinfo="skip",showlegend=False),
                    row=1,col=1)
            else:
                if len(segments):
                    coords = [[],[],[]]
                    for segment in segments:
                        for dim in range(3):
                            coords[dim].extend([float(segment[0,dim]),float(segment[1,dim]),None])
                    fig.add_trace(go.Scatter3d(x=coords[0],y=coords[1],z=coords[2],mode="lines",
                        line=dict(color=color,width=5),name=f"{name} section",hoverinfo="skip",showlegend=False),
                        row=1,col=1)
        fig.update_xaxes(title="XYZ"[ui],range=[-1.35,1.35],constrain="domain",row=row,col=col)
        # Match both plot axes in each section so the physical-looking aspect is not distorted.
        fig.update_yaxes(title="XYZ"[vi],range=[-1.35,1.35],
                         scaleanchor="x" if axis_index==1 else f"x{axis_index}",scaleratio=1,row=row,col=col)
    fig.update_scenes(xaxis=dict(range=[-1.35,1.35],title="X"),
        yaxis=dict(range=[-1.35,1.35],title="Y"),zaxis=dict(range=[-1.35,1.35],title="Z"),
        aspectmode="cube",camera=dict(eye=dict(x=1.5,y=1.5,z=.9)))
    fig.update_layout(height=720,margin=dict(l=12,r=76,t=40,b=35),
        coloraxis=dict(colorscale="Plasma" if uncertainty else "Viridis",cmin=0,cmax=20 if uncertainty else 100,
                       colorbar=dict(title="SD (pp)" if uncertainty else "Burden (%)",tickvals=[0,5,10,15,20] if uncertainty else [0,25,50,75,100])),
        uirevision="spatial-field-demo")
    return fig

